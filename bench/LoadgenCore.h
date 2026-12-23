// The parts of kosh-loadgen that decide what number gets printed, kept apart
// from the sockets so tests/test_loadgen.cpp can check each one exactly.
//
// Histogram     log-linear latency histogram, at most 0.78% above the true value
// ReplyScanner  finds RESP replies in a byte stream, across any read boundary
// intendedNs    when the n-th request of the schedule should be sent
// ConstantArrivals, ConstantSchedule  one connection's and one thread's share of it
// MeasuredSpan  which requests count, decided by when they were due
// judge, Ledger exactly one outcome for every measured request
// computeQuantile  a percentile, or the reason it can't be stated

#pragma once

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <vector>

namespace loadgen {

// Latency histogram in the style of HdrHistogram. Values below 2^kSubBits have
// a bucket each; above that, every power of two is split into 2^kSubBits equal
// buckets, so a bucket's width is at most 1/128 of its lower edge. Recording is
// an array increment: no allocation and no sorting while the test runs.
class Histogram {
public:
    static constexpr unsigned kSubBits = 7;
    static constexpr unsigned kMaxBits = 46;   // 2^46 ns is about 19.5 hours
    static constexpr size_t kBuckets = size_t{kMaxBits - kSubBits + 1} << kSubBits;

    Histogram() : counts_(kBuckets, 0) {}

    static size_t indexOf(uint64_t value) {
        if(value < (uint64_t{1} << kSubBits)) return static_cast<size_t>(value);
        const unsigned msb = 63u - static_cast<unsigned>(__builtin_clzll(value));
        const unsigned shift = msb - kSubBits;
        const uint64_t mantissa = (value >> shift) - (uint64_t{1} << kSubBits);
        return (size_t{shift + 1} << kSubBits) + static_cast<size_t>(mantissa);
    }

    // The largest value that lands in this bucket
    static uint64_t upperEdge(size_t index) {
        if(index < (size_t{1} << kSubBits)) return index;
        const unsigned shift = static_cast<unsigned>(index >> kSubBits) - 1;
        const uint64_t mantissa = index & ((size_t{1} << kSubBits) - 1);
        const uint64_t lower = ((uint64_t{1} << kSubBits) + mantissa) << shift;
        return lower + (uint64_t{1} << shift) - 1;
    }

    void add(uint64_t value) {
        if(value >> kMaxBits) {
            saturated_++;
            value = (uint64_t{1} << kMaxBits) - 1;
        }
        counts_[indexOf(value)]++;
        total_++;
        max_ = std::max(max_, value);
    }

    void merge(const Histogram& other) {
        for(size_t i = 0; i < kBuckets; i++) counts_[i] += other.counts_[i];
        total_ += other.total_;
        saturated_ += other.saturated_;
        max_ = std::max(max_, other.max_);
    }

    // The value at 1-based `rank` in sorted order. Reports the bucket's upper
    // edge, so it can overstate by up to 0.78% and never understates, except
    // that it is capped at the largest value actually recorded.
    uint64_t valueAtRank(uint64_t rank) const {
        if(total_ == 0) return 0;
        uint64_t seen = 0;
        for(size_t i = 0; i < kBuckets; i++) {
            seen += counts_[i];
            if(seen >= rank) return std::min(upperEdge(i), max_);
        }
        return max_;
    }

    uint64_t count() const { return total_; }
    uint64_t max() const { return max_; }
    uint64_t saturated() const { return saturated_; }

    // Calls visit(bucket, count) for each bucket in use, lowest first. Runs can
    // be merged exactly from these; percentiles can't be averaged.
    template<typename Visit>
    void forEachBucket(Visit&& visit) const {
        for(size_t i = 0; i < kBuckets; i++) {
            if(counts_[i] > 0) visit(i, counts_[i]);
        }
    }

private:
    std::vector<uint64_t> counts_;
    uint64_t total_ = 0;
    uint64_t saturated_ = 0;
    uint64_t max_ = 0;
};

enum class ReplyKind { Simple, Integer, Error, Nil, Bulk };

struct Reply {
    ReplyKind kind = ReplyKind::Simple;
    uint64_t length = 0;       // of the text or the value, without type or CRLF
    bool isOk = false;         // exactly +OK
};

// Finds complete RESP replies as bytes arrive. It keeps its state between
// calls, so a reply may be cut anywhere by the network. Only the reply types
// GET and SET produce are accepted; anything else returns false, which means
// the stream can no longer be matched to requests.
class ReplyScanner {
public:
    template<typename OnReply>
    bool feed(const char* data, size_t size, OnReply&& onReply) {
        size_t i = 0;
        while(i < size) {
            switch(state_) {
            case State::Type: {
                const char c = data[i++];
                length_ = 0;
                if(c == '+') { kind_ = ReplyKind::Simple; state_ = State::Line; }
                else if(c == ':') { kind_ = ReplyKind::Integer; state_ = State::Line; }
                else if(c == '-') { kind_ = ReplyKind::Error; state_ = State::Line; }
                else if(c == '$') { digits_ = 0; negative_ = false; state_ = State::Length; }
                else return false;
                break;
            }
            case State::Line: {
                const void* newline = std::memchr(data + i, '\n', size - i);
                const size_t end = newline == nullptr
                    ? size : static_cast<size_t>(static_cast<const char*>(newline) - data);
                for(size_t at = i; at < end && length_ + (at - i) < sizeof(start_); at++) {
                    start_[length_ + (at - i)] = data[at];
                }
                length_ += end - i;
                i = end;
                if(newline == nullptr) break;
                i++;
                state_ = State::Type;
                // length_ includes the \r before the newline
                const bool isOk = kind_ == ReplyKind::Simple && length_ == 3 && std::memcmp(start_, "OK\r", 3) == 0;
                onReply(Reply{kind_, length_ > 0 ? length_ - 1 : 0, isOk});
                break;
            }
            case State::Length: {
                const char c = data[i++];
                if(c == '-' && digits_ == 0 && !negative_) { negative_ = true; }
                else if(c >= '0' && c <= '9' && digits_ < 18) {
                    length_ = length_ * 10 + static_cast<uint64_t>(c - '0');
                    digits_++;
                }
                else if(c == '\r' && digits_ > 0) { state_ = State::LengthEnd; }
                else return false;
                break;
            }
            case State::LengthEnd: {
                if(data[i++] != '\n') return false;
                if(negative_) {
                    if(length_ != 1) return false;     // only $-1, a missing key
                    state_ = State::Type;
                    onReply(Reply{ReplyKind::Nil, 0, false});
                } else {
                    remaining_ = length_ + 2;          // the value and its \r\n
                    state_ = State::Body;
                }
                break;
            }
            case State::Body: {
                const uint64_t available = size - i;
                const uint64_t take = std::min(remaining_, available);
                i += static_cast<size_t>(take);
                remaining_ -= take;
                if(remaining_ == 0) { state_ = State::Type; onReply(Reply{ReplyKind::Bulk, length_, false}); }
                break;
            }
            }
        }
        return true;
    }

private:
    enum class State { Type, Line, Length, LengthEnd, Body };
    State state_ = State::Type;
    ReplyKind kind_ = ReplyKind::Simple;
    bool negative_ = false;
    unsigned digits_ = 0;
    char start_[3] = {};       // the start of a line, enough to recognise OK
    uint64_t length_ = 0;
    uint64_t remaining_ = 0;
};

// When the n-th request (0-based, across all connections) is meant to be sent,
// in ns after the start. Computed from n every time, not by adding a period
// again and again, so rounding never accumulates into a drift in the rate.
inline uint64_t intendedNs(uint64_t n, uint64_t rate) {
    return static_cast<uint64_t>(static_cast<unsigned __int128>(n) * 1000000000u / rate);
}

// The due times of one connection's requests: connection i of C takes requests
// i, i+C, i+2C, ... of the schedule.
class ConstantArrivals {
public:
    ConstantArrivals(uint64_t index, uint64_t connections, uint64_t rate)
        : n_(index), step_(connections), rate_(rate) {}
    uint64_t due() const { return intendedNs(n_, rate_); }
    void advance() { n_ += step_; }

private:
    uint64_t n_;
    uint64_t step_;
    uint64_t rate_;
};

// One thread's share of the schedule: which of its connections has the next
// request, and when that is due. `indexes` are its connections' places in the
// schedule, in increasing order, so taking them in turn gives due times in order.
class ConstantSchedule {
public:
    ConstantSchedule(const std::vector<uint64_t>& indexes, uint64_t connections, uint64_t rate, uint64_t endNs)
        : endNs_(endNs) {
        for(uint64_t index : indexes) arrivals_.emplace_back(index, connections, rate);
        nextDue_ = arrivals_[0].due();
    }

    bool done() const { return nextDue_ >= endNs_; }
    uint64_t nextDue() const { return nextDue_; }

    // Moves past the next request; returns the position of its connection
    size_t take() {
        const size_t taken = cursor_;
        arrivals_[taken].advance();
        if(++cursor_ == arrivals_.size()) cursor_ = 0;
        nextDue_ = arrivals_[cursor_].due();
        return taken;
    }

private:
    std::vector<ConstantArrivals> arrivals_;
    size_t cursor_ = 0;
    uint64_t nextDue_ = 0;
    uint64_t endNs_;
};

// The measured requests are those due in [from, to), in ns after the start.
// Due time decides, not the request's number or when it was really sent, so a
// late request can't slip out of the group it belongs to.
struct MeasuredSpan {
    uint64_t from = 0;
    uint64_t to = 0;
    bool contains(uint64_t due) const { return due >= from && due < to; }
    size_t windowOf(uint64_t due) const { return static_cast<size_t>((due - from) / 1000000000u); }
};

// A request on the wire. Its due time travels with it, so a reply doesn't need
// arithmetic to find out which request it answers.
struct InFlight {
    uint64_t due = 0;
    uint64_t sent = 0;
    bool isSet = false;
};

// One connection's requests on the wire, oldest first. Grows to the deepest the
// socket buffers ever hold, then stops allocating.
class InFlightQueue {
public:
    InFlightQueue() : items_(64) {}
    void push(const InFlight& item) {
        if(size_ == items_.size()) grow();
        items_[(head_ + size_) & (items_.size() - 1)] = item;
        size_++;
    }
    bool empty() const { return size_ == 0; }
    InFlight pop() {
        const InFlight item = items_[head_];
        head_ = (head_ + 1) & (items_.size() - 1);
        size_--;
        return item;
    }

private:
    void grow() {
        std::vector<InFlight> bigger(items_.size() * 2);
        for(size_t i = 0; i < size_; i++) bigger[i] = items_[(head_ + i) & (items_.size() - 1)];
        items_.swap(bigger);
        head_ = 0;
    }
    std::vector<InFlight> items_;
    size_t head_ = 0;
    size_t size_ = 0;
};

// How every measured request ended: exactly one of these, so they always add
// up to the number scheduled.
struct Outcomes {
    uint64_t good = 0;             // the right reply, within the deadline
    uint64_t late = 0;             // the right reply, after it
    uint64_t wrong = 0;            // a missing key, a value of another length, another type
    uint64_t serverError = 0;      // an error reply
    uint64_t neverSent = 0;        // not fully handed to the kernel when the run ended
    uint64_t noReply = 0;          // sent, and still unanswered then
    uint64_t connectionLost = 0;   // its connection died before the answer

    uint64_t total() const {
        return good + late + wrong + serverError + neverSent + noReply + connectionLost;
    }
    void add(const Outcomes& other) {
        good += other.good;
        late += other.late;
        wrong += other.wrong;
        serverError += other.serverError;
        neverSent += other.neverSent;
        noReply += other.noReply;
        connectionLost += other.connectionLost;
    }
};

enum class Verdict { Good, Late, Wrong, ServerError };

constexpr uint64_t kNoDeadline = UINT64_MAX;

// What an answered request counts as. Compared with the exact latency, never
// with a histogram bucket: a bucket's edge can be 0.78% past the deadline.
inline Verdict judge(const Reply& reply, bool isSet, uint64_t valueSize, uint64_t latency, uint64_t deadline) {
    if(reply.kind == ReplyKind::Error) return Verdict::ServerError;
    const bool right = isSet ? reply.isOk : reply.kind == ReplyKind::Bulk && reply.length == valueSize;
    if(!right) return Verdict::Wrong;
    return latency <= deadline ? Verdict::Good : Verdict::Late;
}

// One connection's measured requests. The unanswered ones are sorted out once,
// at the end, from three counters: whatever happened to the connection, and
// whenever, each request is counted once.
class Ledger {
public:
    void scheduled() { scheduled_++; }
    void sent() { sent_++; }
    void answered(Verdict verdict) {
        answered_++;
        switch(verdict) {
        case Verdict::Good: outcomes_.good++; break;
        case Verdict::Late: outcomes_.late++; break;
        case Verdict::Wrong: outcomes_.wrong++; break;
        case Verdict::ServerError: outcomes_.serverError++; break;
        }
    }

    Outcomes settle(bool connectionDied) const {
        Outcomes all = outcomes_;
        if(connectionDied) {
            all.connectionLost = scheduled_ - answered_;
        } else {
            all.noReply = sent_ - answered_;
            all.neverSent = scheduled_ - sent_;
        }
        return all;
    }

private:
    uint64_t scheduled_ = 0;
    uint64_t sent_ = 0;
    uint64_t answered_ = 0;
    Outcomes outcomes_;
};

// The rules for when a percentile may be printed

// At least this many samples must lie above a percentile. With fewer, the
// normal approximation behind its confidence interval doesn't hold, and the
// percentile is in effect one of the last few samples: p99.9 needs 10,000.
constexpr uint64_t kMinSamplesAbove = 10;

// Latency from the intended time includes the generator's own lateness. If that
// lateness is over 1/10 of a percentile, the number says more about this client
// than about the server.
constexpr uint64_t kMaxClientLagDivisor = 10;

enum class QuantileStatus { Ok, TooFewSamples, Unfinished, ClientLate };

struct Quantile {
    uint32_t ppm = 0;                  // 999000 is p99.9
    QuantileStatus status = QuantileStatus::TooFewSamples;
    uint64_t rank = 0;
    uint64_t value = 0;
    uint64_t ciLow = 0;                // 95% confidence interval for the value
    uint64_t ciHigh = 0;
    uint64_t clientLag = 0;            // the generator's lateness at this percentile
    uint64_t samplesAbove = 0;
    unsigned windowsAbove = 0;         // how many 1 s windows reached the value
};

// Nearest-rank percentile: the smallest rank with at least ppm/1e6 of the
// samples at or below it. Integer arithmetic, because 0.999 * 1000 in floating
// point is not 999.
inline uint64_t rankOf(uint32_t ppm, uint64_t n) {
    if(n == 0) return 0;
    const auto rank = (static_cast<unsigned __int128>(n) * ppm + 999999u) / 1000000u;
    return std::max<uint64_t>(static_cast<uint64_t>(rank), 1);
}

// `unfinished` requests were scheduled and never answered. They count toward
// the total as slower than everything recorded, the only assumption that can't
// make the tail look better than it was.
//
// The interval comes from order statistics: the number of samples below the
// true percentile is binomial. That assumes independent samples, which a
// single stall breaks, so windowsAbove reports how many separate seconds the
// tail came from.
inline Quantile computeQuantile(const Histogram& latency, uint64_t unfinished, uint32_t ppm,
                                const Histogram* clientLag,
                                const std::vector<uint64_t>& windowMax) {
    Quantile q;
    q.ppm = ppm;
    const uint64_t answered = latency.count();
    const uint64_t n = answered + unfinished;
    if(n == 0) return q;

    q.rank = rankOf(ppm, n);
    q.samplesAbove = n - q.rank;
    if(q.samplesAbove < kMinSamplesAbove) return q;

    const double p = ppm / 1e6;
    const double spread = 1.96 * std::sqrt(static_cast<double>(n) * p * (1.0 - p));
    const double lowRank = std::floor(static_cast<double>(q.rank) - spread);
    const double highRank = std::ceil(static_cast<double>(q.rank) + spread);
    const uint64_t low = lowRank < 1.0 ? 1 : static_cast<uint64_t>(lowRank);
    const uint64_t high = std::min(n, static_cast<uint64_t>(highRank));
    if(high > answered) {
        q.status = QuantileStatus::Unfinished;
        return q;
    }

    q.value = latency.valueAtRank(q.rank);
    q.ciLow = latency.valueAtRank(low);
    q.ciHigh = latency.valueAtRank(high);
    for(uint64_t windowPeak : windowMax) {
        if(windowPeak >= q.value) q.windowsAbove++;
    }
    q.status = QuantileStatus::Ok;

    if(clientLag != nullptr && clientLag->count() > 0) {
        q.clientLag = clientLag->valueAtRank(rankOf(ppm, clientLag->count()));
        if(q.clientLag * kMaxClientLagDivisor > q.value) q.status = QuantileStatus::ClientLate;
    }
    return q;
}

} // namespace loadgen
