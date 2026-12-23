// Exact checks of what kosh-loadgen prints: the histogram, the RESP reply
// scanner, the schedule, the one outcome each request ends in, and the rules
// for refusing a percentile.

#include "../bench/LoadgenCore.h"

#include <iostream>
#include <random>
#include <string>
#include <utility>
#include <vector>

using namespace loadgen;

namespace {

int failures = 0;

void check(bool ok, const std::string& what) {
    if(!ok) {
        std::cout << "FAILED: " << what << "\n";
        failures++;
    }
}

void testHistogramBuckets() {
    for(uint64_t v = 0; v < 128; v++) {
        check(Histogram::upperEdge(Histogram::indexOf(v)) == v, "small values are exact: " + std::to_string(v));
    }
    // Buckets must be contiguous: no value falls between two of them
    for(size_t i = 1; i < Histogram::kBuckets; i++) {
        check(Histogram::indexOf(Histogram::upperEdge(i - 1)) == i - 1, "upper edge maps back: " + std::to_string(i));
        check(Histogram::indexOf(Histogram::upperEdge(i - 1) + 1) == i, "next value is the next bucket: " + std::to_string(i));
    }
    check(Histogram::indexOf((uint64_t{1} << Histogram::kMaxBits) - 1) == Histogram::kBuckets - 1, "last bucket");
}

void testHistogramErrorBound() {
    std::mt19937_64 rng(7);
    for(int i = 0; i < 200000; i++) {
        const unsigned bits = 1 + static_cast<unsigned>(rng() % (Histogram::kMaxBits - 1));
        const uint64_t v = rng() & ((uint64_t{1} << bits) - 1);
        const uint64_t edge = Histogram::upperEdge(Histogram::indexOf(v));
        check(edge >= v, "upper edge is not below the value");
        check(static_cast<double>(edge - v) <= static_cast<double>(v) / 128.0, "within 1/128: " + std::to_string(v));
    }
}

void testRanksAndMerge() {
    Histogram h, a, b;
    for(uint64_t v = 1; v <= 1000; v++) {
        h.add(v);
        (v % 2 ? a : b).add(v);
    }
    check(h.count() == 1000 && h.max() == 1000, "count and max");
    for(uint64_t rank = 1; rank <= 1000; rank++) {
        const uint64_t got = h.valueAtRank(rank);
        check(got >= rank && static_cast<double>(got - rank) <= static_cast<double>(rank) / 128.0,
              "rank " + std::to_string(rank) + " gave " + std::to_string(got));
    }
    check(h.valueAtRank(1000) == 1000, "the top rank is the exact maximum");
    a.merge(b);
    check(a.count() == 1000 && a.max() == 1000, "merged count and max");
    for(uint64_t rank = 1; rank <= 1000; rank += 7) {
        check(a.valueAtRank(rank) == h.valueAtRank(rank), "merging equals adding to one");
    }

    Histogram top;
    top.add(uint64_t{1} << 50);
    check(top.saturated() == 1 && top.max() == (uint64_t{1} << Histogram::kMaxBits) - 1, "too large a value is clamped and counted");
}

void testRankOf() {
    check(rankOf(999000, 1000) == 999, "p99.9 of 1000 is rank 999");
    check(rankOf(999000, 10000) == 9990, "p99.9 of 10000");
    check(rankOf(500000, 1) == 1 && rankOf(500000, 2) == 1 && rankOf(500000, 3) == 2, "p50 nearest rank");
    check(rankOf(990000, 101) == 100, "rounds up");
    check(rankOf(999900, 10000000000000ull) == 9999000000000ull, "large n stays exact");
}

void testSchedule() {
    check(intendedNs(0, 1000) == 0, "starts at zero");
    check(intendedNs(333, 333) == 1000000000, "a second of a rate with no exact period");
    check(intendedNs(3000000000ull, 1000000) == 3000000000000ull, "no overflow at billions of requests");
    check(intendedNs(1000000000000ull, 1000000000) == 1000000000000ull, "n * 1e9 past 64 bits");
    uint64_t previous = 0;
    for(uint64_t n = 1; n < 100000; n++) {
        const uint64_t t = intendedNs(n, 7919);
        check(t > previous, "strictly increasing");
        previous = t;
    }
}

// What the schedule was before it was split by connection: request n belongs to
// connection n % C and is due at intendedNs(n). Constant mode must not have moved.
void testConstantScheduleMatchesTheFormula() {
    struct Case { uint64_t connections, threads, rate, warmup, duration; };
    for(const Case& k : {Case{8, 1, 1000, 1, 3}, Case{64, 4, 7919, 2, 2}, Case{7, 3, 333, 0, 5},
                         Case{5, 5, 3, 1, 4}, Case{100, 6, 50, 1, 1}}) {
        const uint64_t total = k.rate * (k.warmup + k.duration);
        const MeasuredSpan span{k.warmup * 1000000000, (k.warmup + k.duration) * 1000000000};
        uint64_t seen = 0, measured = 0;
        bool same = true;
        for(uint64_t t = 0; t < k.threads; t++) {
            std::vector<uint64_t> places;
            for(uint64_t i = t; i < k.connections; i += k.threads) places.push_back(i);
            ConstantSchedule schedule(places, k.connections, k.rate, span.to);
            uint64_t cycle = 0;
            size_t cursor = 0;
            while(!schedule.done()) {
                const uint64_t n = cycle * k.connections + places[cursor];
                same = same && n < total && schedule.nextDue() == intendedNs(n, k.rate);
                same = same && span.contains(schedule.nextDue()) == (n >= k.rate * k.warmup);
                measured += span.contains(schedule.nextDue()) ? 1 : 0;
                const size_t taken = schedule.take();      // always, or a failure would loop forever
                same = same && taken == cursor;
                seen++;
                if(++cursor == places.size()) { cursor = 0; cycle++; }
            }
        }
        const std::string name = std::to_string(k.connections) + " connections at " + std::to_string(k.rate) + "/s";
        check(same, "same requests, same due times: " + name);
        check(seen == total, "every request, once: " + name);
        check(measured == k.rate * k.duration, "measured by due time: " + name);
    }
}

void testMeasuredSpan() {
    const MeasuredSpan span{2000000000, 5000000000};
    check(!span.contains(1999999999) && span.contains(2000000000), "the span starts at the end of the warm-up");
    check(span.contains(4999999999) && !span.contains(5000000000), "and ends before the first request after it");
    check(span.windowOf(2000000000) == 0 && span.windowOf(2999999999) == 0 && span.windowOf(3000000000) == 1 &&
          span.windowOf(4999999999) == 2, "one window per second");
}

void testInFlightQueue() {
    // Interleaved, so that it wraps around and grows while wrapped
    InFlightQueue queue;
    uint64_t pushed = 0, popped = 0;
    bool same = true;
    auto pop = [&] {
        const InFlight item = queue.pop();
        same = same && item.due == popped && item.sent == popped * 3 && item.isSet == (popped % 5 == 0);
        popped++;
    };
    for(int round = 0; round < 200; round++) {
        for(int i = 0; i < 7; i++, pushed++) queue.push({pushed, pushed * 3, pushed % 5 == 0});
        for(int i = 0; i < 4; i++) pop();
    }
    while(!queue.empty()) pop();
    check(same && popped == pushed, "each request keeps its own due time, in order");
}

struct Scanned {
    std::vector<Reply> all;
    size_t replies = 0;
    size_t errors = 0;
    bool ok = true;
};

Scanned scanInPieces(const std::string& bytes, const std::vector<size_t>& cuts) {
    ReplyScanner scanner;
    Scanned out;
    size_t from = 0;
    auto onReply = [&](const Reply& reply) {
        out.all.push_back(reply);
        out.replies++;
        if(reply.kind == ReplyKind::Error) out.errors++;
    };
    for(size_t cut : cuts) {
        out.ok = scanner.feed(bytes.data() + from, cut - from, onReply) && out.ok;
        from = cut;
    }
    out.ok = scanner.feed(bytes.data() + from, bytes.size() - from, onReply) && out.ok;
    return out;
}

void testReplyScanner() {
    // A value may hold anything, including what looks like the end of a line
    const std::string stream =
        "+OK\r\n:42\r\n-ERR no\r\n$-1\r\n$0\r\n\r\n$5\r\nhello\r\n$9\r\n$3\r\n+OK\r\n\r\n-WRONGTYPE x\r\n+OK\r\n";
    const size_t replies = 9, errors = 2;

    Scanned whole = scanInPieces(stream, {});
    check(whole.ok && whole.replies == replies && whole.errors == errors, "the whole stream at once");
    for(size_t cut = 0; cut <= stream.size(); cut++) {
        Scanned s = scanInPieces(stream, {cut});
        check(s.ok && s.replies == replies && s.errors == errors, "cut at byte " + std::to_string(cut));
    }
    std::vector<size_t> everyByte;
    for(size_t i = 1; i < stream.size(); i++) everyByte.push_back(i);
    Scanned bytes = scanInPieces(stream, everyByte);
    check(bytes.ok && bytes.replies == replies && bytes.errors == errors, "one byte at a time");

    for(const char* bad : {"*1\r\n", "?\r\n", "$x\r\n", "$-2\r\n", "$-\r\n", "$\r\n", "$5\rX", "$--1\r\n", "$1234567890123456789\r\n"}) {
        check(!scanInPieces(bad, {}).ok, std::string("rejected: ") + bad);
    }
    Scanned partial = scanInPieces("$5\r\nhel", {});
    check(partial.ok && partial.replies == 0, "an unfinished value isn't a reply yet");
}

void testReplyKinds() {
    struct Expected { const char* bytes; ReplyKind kind; uint64_t length; bool isOk; };
    const std::vector<Expected> expected = {
        {"+OK\r\n", ReplyKind::Simple, 2, true},
        {"+OKAY\r\n", ReplyKind::Simple, 4, false},
        {"+O\r\n", ReplyKind::Simple, 1, false},
        {"+QUEUED\r\n", ReplyKind::Simple, 6, false},
        {"-OK\r\n", ReplyKind::Error, 2, false},
        {"-ERR no\r\n", ReplyKind::Error, 6, false},
        {":42\r\n", ReplyKind::Integer, 2, false},
        {"$-1\r\n", ReplyKind::Nil, 0, false},
        {"$0\r\n\r\n", ReplyKind::Bulk, 0, false},
        {"$2\r\nOK\r\n", ReplyKind::Bulk, 2, false},
        {"$11\r\n+OK\r\n-ERR\r\n\r\n", ReplyKind::Bulk, 11, false},
        {"+OK\r\n", ReplyKind::Simple, 2, true},
    };
    std::string stream;
    for(const Expected& e : expected) stream += e.bytes;
    std::vector<size_t> everyByte;
    for(size_t i = 1; i < stream.size(); i++) everyByte.push_back(i);

    auto matches = [&](const Scanned& s) {
        if(!s.ok || s.all.size() != expected.size()) return false;
        for(size_t i = 0; i < expected.size(); i++) {
            const Reply& got = s.all[i];
            if(got.kind != expected[i].kind || got.length != expected[i].length || got.isOk != expected[i].isOk) return false;
        }
        return true;
    };
    check(matches(scanInPieces(stream, everyByte)), "kinds and lengths, one byte at a time");
    for(size_t cut = 0; cut <= stream.size(); cut++) {
        check(matches(scanInPieces(stream, {cut})), "kinds and lengths, cut at byte " + std::to_string(cut));
    }
}

void testJudge() {
    const Reply ok{ReplyKind::Simple, 2, true}, value{ReplyKind::Bulk, 64, false}, nil{ReplyKind::Nil, 0, false};
    const uint64_t deadline = 5000000;

    check(judge(value, false, 64, deadline - 1, deadline) == Verdict::Good, "1 ns before the deadline is good");
    check(judge(value, false, 64, deadline, deadline) == Verdict::Good, "exactly on the deadline is good");
    check(judge(value, false, 64, deadline + 1, deadline) == Verdict::Late, "1 ns after the deadline is late");
    check(judge(ok, true, 64, deadline + 1, deadline) == Verdict::Late, "a SET can be late too");
    check(judge(value, false, 64, UINT64_MAX - 1, kNoDeadline) == Verdict::Good, "without a deadline nothing is late");

    check(judge(nil, false, 64, 1, deadline) == Verdict::Wrong, "a missing key isn't good");
    check(judge(nil, false, 0, 1, deadline) == Verdict::Wrong, "a missing key isn't an empty value");
    check(judge(Reply{ReplyKind::Bulk, 63, false}, false, 64, 1, deadline) == Verdict::Wrong, "a value of another length");
    check(judge(ok, false, 64, 1, deadline) == Verdict::Wrong, "+OK to a GET");
    check(judge(value, true, 64, 1, deadline) == Verdict::Wrong, "a value to a SET");
    check(judge(Reply{ReplyKind::Simple, 6, false}, true, 64, 1, deadline) == Verdict::Wrong, "+QUEUED to a SET");
    check(judge(nil, false, 64, deadline + 1, deadline) == Verdict::Wrong, "wrong wins over late");
    check(judge(Reply{ReplyKind::Error, 6, false}, false, 64, deadline + 1, deadline) == Verdict::ServerError, "an error is an error, late or not");
}

// Random connections that stop at a random point, some because they died. A
// second count, request by request, says what the ledger should have found.
void testEveryRequestHasOneOutcome() {
    std::mt19937_64 rng(11);
    bool same = true, complete = true;
    Outcomes all;
    uint64_t scheduledInAll = 0;
    for(int run = 0; run < 20000; run++) {
        const uint64_t scheduled = rng() % 20;
        const uint64_t sent = rng() % (scheduled + 1);
        const uint64_t answered = rng() % (sent + 1);
        const bool died = rng() % 3 == 0;

        Ledger ledger;
        Outcomes expected;
        for(uint64_t i = 0; i < scheduled; i++) {
            ledger.scheduled();
            if(i < sent) ledger.sent();
            if(i < answered) {
                const auto verdict = static_cast<Verdict>(rng() % 4);
                ledger.answered(verdict);
                if(verdict == Verdict::Good) expected.good++;
                else if(verdict == Verdict::Late) expected.late++;
                else if(verdict == Verdict::Wrong) expected.wrong++;
                else expected.serverError++;
            } else if(died) {
                expected.connectionLost++;
            } else if(i < sent) {
                expected.noReply++;
            } else {
                expected.neverSent++;
            }
        }
        const Outcomes got = ledger.settle(died);
        complete = complete && got.total() == scheduled;
        same = same && got.good == expected.good && got.late == expected.late && got.wrong == expected.wrong &&
               got.serverError == expected.serverError && got.neverSent == expected.neverSent &&
               got.noReply == expected.noReply && got.connectionLost == expected.connectionLost;
        all.add(got);
        scheduledInAll += scheduled;
    }
    check(complete, "the outcomes add up to the requests scheduled");
    check(same, "each request has the outcome it should");
    check(all.total() == scheduledInAll, "and still add up over all connections");
}

void testHistogramBucketsRebuildIt() {
    Histogram h;
    std::mt19937_64 rng(5);
    for(int i = 0; i < 5000; i++) h.add(rng() % 100000000);
    uint64_t count = 0;
    size_t last = 0;
    bool rising = true;
    std::vector<std::pair<size_t, uint64_t>> pairs;
    h.forEachBucket([&](size_t bucket, uint64_t n) {
        rising = rising && n > 0 && (pairs.empty() || bucket > last);
        last = bucket;
        count += n;
        pairs.emplace_back(bucket, n);
    });
    check(rising && count == h.count(), "every sample, in rising buckets");
    uint64_t seen = 0, p50 = 0;
    for(const auto& [bucket, n] : pairs) {
        seen += n;
        if(seen >= rankOf(500000, count)) { p50 = Histogram::upperEdge(bucket); break; }
    }
    check(p50 == h.valueAtRank(rankOf(500000, count)), "the pairs give the same percentile");
}

Histogram uniformHistogram(uint64_t n) {
    Histogram h;
    for(uint64_t v = 1; v <= n; v++) h.add(v * 1000);
    return h;
}

void testRefusals() {
    const std::vector<uint64_t> noWindows;

    // 10 samples above is the line
    Histogram exactly = uniformHistogram(10000);
    Quantile ok = computeQuantile(exactly, 0, 999000, nullptr, noWindows);
    check(ok.status == QuantileStatus::Ok && ok.samplesAbove == 10, "p99.9 of 10000 is allowed");
    Histogram short_ = uniformHistogram(9999);
    Quantile few = computeQuantile(short_, 0, 999000, nullptr, noWindows);
    check(few.status == QuantileStatus::TooFewSamples, "p99.9 of 9999 is refused");
    check(computeQuantile(Histogram(), 0, 500000, nullptr, noWindows).status == QuantileStatus::TooFewSamples, "no data");

    // The interval brackets the value and holds real values
    Quantile p50 = computeQuantile(exactly, 0, 500000, nullptr, noWindows);
    check(p50.ciLow <= p50.value && p50.value <= p50.ciHigh && p50.ciLow < p50.ciHigh, "interval brackets the value");
    // Ranks 5000 +- 98, and a bucket reports up to 1/128 above the true value
    check(p50.ciLow >= 4902000 && p50.ciHigh <= 5098000 + 5098000 / 128, "p50 interval has the expected width");

    // Unanswered requests count as slower than everything seen
    Quantile partly = computeQuantile(exactly, 100, 990000, nullptr, noWindows);
    check(partly.status == QuantileStatus::Unfinished, "p99 falls among the unanswered");
    Quantile lower = computeQuantile(exactly, 100, 500000, nullptr, noWindows);
    check(lower.status == QuantileStatus::Ok && lower.rank == 5050, "p50 is still known, ranked over all requests");

    // The generator's own lateness
    Histogram quietLag, lateLag;
    for(int i = 0; i < 10000; i++) { quietLag.add(100); lateLag.add(2000000); }
    check(computeQuantile(exactly, 0, 990000, &quietLag, noWindows).status == QuantileStatus::Ok, "a punctual generator passes");
    Quantile late = computeQuantile(exactly, 0, 990000, &lateLag, noWindows);
    check(late.status == QuantileStatus::ClientLate && late.clientLag >= 2000000, "a late generator is refused");

    // Which seconds the tail came from
    std::vector<uint64_t> oneSpike{100, 100, 99999999, 100};
    check(computeQuantile(exactly, 0, 500000, nullptr, oneSpike).windowsAbove == 1, "one second reached it");
    std::vector<uint64_t> everySecond(5, 99999999);
    check(computeQuantile(exactly, 0, 500000, nullptr, everySecond).windowsAbove == 5, "every second reached it");
}

} // namespace

int main() {
    testHistogramBuckets();
    testHistogramErrorBound();
    testRanksAndMerge();
    testRankOf();
    testSchedule();
    testConstantScheduleMatchesTheFormula();
    testMeasuredSpan();
    testInFlightQueue();
    testReplyScanner();
    testReplyKinds();
    testJudge();
    testEveryRequestHasOneOutcome();
    testHistogramBucketsRebuildIt();
    testRefusals();
    std::cout << (failures == 0 ? "ALL PASSED\n" : "SOME FAILED\n");
    return failures == 0 ? 0 : 1;
}
