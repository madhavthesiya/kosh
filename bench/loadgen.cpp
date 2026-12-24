// kosh-loadgen: an open-loop load generator for Redis-compatible servers.
//
// redis-benchmark sends a request, waits for the reply, then sends the next.
// If the server stalls for a second, the client stops sending for a second too,
// so the requests that a real stream of users would have sent in that second
// are never made and never measured. That is coordinated omission, and it makes
// the tail look far better than it was.
//
// This tool uses wrk2's method over RESP: every request has a time it should be
// sent, fixed before the run starts, and latency counts from that time. Requests
// go out on schedule whether or not earlier replies have arrived. YCSB (with
// measurement.interval=intended) and dfly_bench's negative --qps got here first.
//
// Each percentile is printed only if the run can support it (LoadgenCore.h).
// Taken from Lancet (ATC 2019): say N/A rather than print a number that isn't
// backed by the data.
//
// Every measured request ends in exactly one outcome (good, late, wrong, ...),
// so requests that failed or never left can't drop out of the result.
//
// Traffic classes (--class) run side by side, each with connections and threads
// of its own. On one connection a small reply would wait behind a large one
// because RESP answers in order, which says nothing about the server.
//
// Each thread spins instead of sleeping, so it needs a core of its own: waking
// from a sleep takes tens of microseconds, which would be counted as server
// latency. Linux only (epoll).
//
// Build: cmake --build build --target kosh-loadgen
// Run:   ./build/kosh-loadgen --port 6380 --rate 50000 --duration 30

#include "LoadgenCore.h"
#include "LoadgenWorkload.h"

#include <arpa/inet.h>
#include <fcntl.h>
#include <netdb.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <sys/epoll.h>
#include <sys/socket.h>
#include <unistd.h>

#include <algorithm>
#include <cerrno>
#include <chrono>
#include <csignal>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <iterator>
#include <sstream>
#include <string>
#include <thread>
#include <utility>
#include <vector>

using namespace loadgen;

namespace {

const uint64_t kNsPerSec = 1000000000;
const int kSendsPerPoll = 64;          // sends before replies are read again
const int kKeyDigits = 12;

struct Config {
    std::string host = "127.0.0.1";
    std::string port = "6379";          // or, with --ports, the list as given
    std::vector<std::string> ports;     // one per server instance
    std::vector<ClassConfig> classes;
    uint64_t duration = 30;
    uint64_t warmup = 2;
    uint64_t drain = 10;
    uint64_t seed = 1;
    uint64_t deadlineUs = 0;            // 0: none, so no reply is late
    bool prefill = true;
    bool prefillOnly = false;
    std::string jsonPath;
};

uint64_t nowNs() {
    return static_cast<uint64_t>(std::chrono::duration_cast<std::chrono::nanoseconds>(
        std::chrono::steady_clock::now().time_since_epoch()).count());
}

struct Conn {
    Conn(const ClassPlan& plan, uint64_t number) : index(number), requests(plan, number) {}

    int fd = -1;
    uint64_t index;            // its number within the class
    RequestStream requests;    // the next request to start
    uint64_t scheduled = 0;    // requests that have come due
    uint64_t sent = 0;         // requests started on the wire
    uint64_t replied = 0;
    bool blocked = false;      // the socket is full; waiting for EPOLLOUT
    bool dead = false;
    std::string out;           // the request being written
    size_t outOffset = 0;
    InFlight writing;          // what `out` holds
    InFlightQueue inFlight;
    ReplyScanner scanner;
    Ledger ledger;
};

struct Result {
    Histogram intended;        // latency from the scheduled time
    Histogram actual;          // latency from when the kernel took the request
    Histogram lag;             // how late the generator itself was
    std::vector<uint64_t> windowMax;
    std::vector<uint64_t> windowScheduled;   // per second of due time
    std::vector<uint64_t> windowGood;
    std::vector<uint64_t> sentPerKey;
    uint64_t sentPerPhase[2] = {0, 0};       // before and after the hot set moved
    Outcomes outcomes;
    uint64_t recorded = 0;
    uint64_t scheduledMeasured = 0;
    uint64_t errors = 0;
    uint64_t lost = 0;
    uint64_t protocolErrors = 0;

    explicit Result(uint64_t seconds)
        : windowMax(seconds, 0), windowScheduled(seconds, 0), windowGood(seconds, 0) {}

    void add(const Result& other) {
        intended.merge(other.intended);
        actual.merge(other.actual);
        lag.merge(other.lag);
        outcomes.add(other.outcomes);
        recorded += other.recorded;
        scheduledMeasured += other.scheduledMeasured;
        errors += other.errors;
        lost += other.lost;
        protocolErrors += other.protocolErrors;
        for(size_t i = 0; i < windowMax.size(); i++) {
            windowMax[i] = std::max(windowMax[i], other.windowMax[i]);
            windowScheduled[i] += other.windowScheduled[i];
            windowGood[i] += other.windowGood[i];
        }
        sentPerPhase[0] += other.sentPerPhase[0];
        sentPerPhase[1] += other.sentPerPhase[1];
        if(sentPerKey.size() < other.sentPerKey.size()) sentPerKey.resize(other.sentPerKey.size(), 0);
        for(size_t i = 0; i < other.sentPerKey.size(); i++) sentPerKey[i] += other.sentPerKey[i];
    }
};

class RequestBuilder {
public:
    explicit RequestBuilder(const ClassConfig& config)
        : value_(config.valueSize, 'x'), keyPrefix_(config.tag.empty() ? "key:" : "{" + config.tag + "}:key:"),
          valueHeader_("$" + std::to_string(config.valueSize) + "\r\n") {
        lengthPrefix_ = "$" + std::to_string(keyPrefix_.size() + kKeyDigits) + "\r\n";
    }

    void build(std::string& out, uint64_t key, bool isSet) {
        if(isSet) buildSet(out, key);
        else buildGet(out, key);
    }

    void buildSet(std::string& out, uint64_t key) {
        out.assign("*3\r\n$3\r\nSET\r\n");
        appendKey(out, key);
        out.append(valueHeader_).append(value_).append("\r\n");
    }

    std::string keyName(uint64_t key) const {
        std::string name = keyPrefix_;
        appendDigits(name, key);
        return name;
    }

private:
    void buildGet(std::string& out, uint64_t key) {
        out.assign("*2\r\n$3\r\nGET\r\n");
        appendKey(out, key);
    }

    void appendKey(std::string& out, uint64_t key) {
        out.append(lengthPrefix_).append(keyPrefix_);
        appendDigits(out, key);
        out.append("\r\n");
    }

    static void appendDigits(std::string& out, uint64_t key) {
        char digits[kKeyDigits];
        for(int i = kKeyDigits - 1; i >= 0; i--) {
            digits[i] = static_cast<char>('0' + key % 10);
            key /= 10;
        }
        out.append(digits, kKeyDigits);
    }

    std::string value_;
    std::string keyPrefix_;
    std::string lengthPrefix_;
    std::string valueHeader_;
};

// One thread's connections, all of one class, and its pass through their
// schedule. dealConnections gives each of the class's threads an even part of
// the traffic.
class Worker {
public:
    Worker(const Config& config, const ClassPlan& plan, std::vector<Conn>& conns, uint64_t startNs)
        : config_(config), plan_(plan), conns_(conns), startNs_(startNs), builder_(plan.config()),
          span_{config.warmup * kNsPerSec, (config.warmup + config.duration) * kNsPerSec},
          schedule_(arrivalsOf(plan, conns), span_.to),
          deadlineNs_(config.deadlineUs == 0 ? kNoDeadline : config.deadlineUs * 1000),
          result_(config.duration) {}

    void run() {
        epoll_ = epoll_create1(0);
        for(Conn& c : conns_) control(c, EPOLL_CTL_ADD, EPOLLIN);

        while(nowNs() < startNs_) {}
        const uint64_t giveUpAt = startNs_ + span_.to + config_.drain * kNsPerSec;

        std::vector<char> buffer(64 * 1024);
        epoll_event events[64];
        while(true) {
            sendDue();
            const int ready = epoll_wait(epoll_, events, 64, 0);
            for(int i = 0; i < ready; i++) {
                handleEvent(*static_cast<Conn*>(events[i].data.ptr), events[i].events, buffer);
            }
            if(schedule_.done() && outstanding_ == 0) break;
            if(schedule_.done() && nowNs() >= giveUpAt) break;
        }
        close(epoll_);
        for(const Conn& c : conns_) result_.outcomes.add(c.ledger.settle(c.dead));
        countTraffic();
    }

    Result& result() { return result_; }

private:
    static std::vector<Arrivals> arrivalsOf(const ClassPlan& plan, const std::vector<Conn>& conns) {
        std::vector<Arrivals> arrivals;
        for(const Conn& c : conns) arrivals.push_back(plan.arrivalsOf(c.index));
        return arrivals;
    }

    // Which keys the measured requests were for. Counting them as they were sent
    // would cost a cache miss each; the streams can simply be walked again.
    void countTraffic() {
        result_.sentPerKey.assign(plan_.config().keys, 0);
        for(const Conn& c : conns_) {
            RequestStream again(plan_, c.index);
            for(uint64_t i = 0; i < c.sent; i++) {
                const Request r = again.next();
                if(!span_.contains(r.due)) continue;
                result_.sentPerKey[r.key]++;
                result_.sentPerPhase[plan_.phaseOf(r.due)]++;
            }
        }
    }

    // Everything due goes out now, a bounded number at a time so a generator
    // that has fallen behind still reads replies.
    void sendDue() {
        for(int i = 0; i < kSendsPerPoll; i++) {
            if(schedule_.done()) return;
            const uint64_t intended = schedule_.nextDue();
            const uint64_t due = startNs_ + intended;
            const uint64_t now = nowNs();
            if(due > now) return;

            Conn& c = conns_[schedule_.take()];
            const bool measured = span_.contains(intended);
            if(measured) {
                c.ledger.scheduled();
                result_.scheduledMeasured++;
                result_.windowScheduled[span_.windowOf(intended)]++;
            }
            if(c.dead) continue;
            c.scheduled++;
            outstanding_++;
            // A full socket means the server isn't reading: that wait belongs
            // to the server, and isn't the generator being late.
            if(!c.blocked) {
                if(measured) result_.lag.add(now - due);
                flush(c);
            }
        }
    }

    void flush(Conn& c) {
        while(!c.blocked && !c.dead) {
            if(c.outOffset == c.out.size()) {
                if(c.sent == c.scheduled) return;
                const Request request = c.requests.next();
                c.writing.due = request.due;
                c.writing.isSet = request.isSet;
                builder_.build(c.out, request.key, request.isSet);
                c.outOffset = 0;
                c.sent++;
            }
            const ssize_t written = send(c.fd, c.out.data() + c.outOffset,
                                         c.out.size() - c.outOffset, MSG_NOSIGNAL);
            if(written > 0) {
                c.outOffset += static_cast<size_t>(written);
                if(c.outOffset == c.out.size()) {
                    c.writing.sent = nowNs();
                    c.inFlight.push(c.writing);
                    if(span_.contains(c.writing.due)) c.ledger.sent();
                }
            } else if(written < 0 && errno == EINTR) {
                continue;
            } else if(written < 0 && (errno == EAGAIN || errno == EWOULDBLOCK)) {
                c.blocked = true;
                control(c, EPOLL_CTL_MOD, EPOLLIN | EPOLLOUT);
            } else {
                markDead(c);
            }
        }
    }

    void handleEvent(Conn& c, uint32_t events, std::vector<char>& buffer) {
        if(c.dead) return;
        if(events & EPOLLOUT) {
            c.blocked = false;
            control(c, EPOLL_CTL_MOD, EPOLLIN);
            flush(c);
        }
        if(events & (EPOLLIN | EPOLLHUP | EPOLLERR)) readReplies(c, buffer);
    }

    void readReplies(Conn& c, std::vector<char>& buffer) {
        // Stamped before the read: the bytes were already waiting when
        // epoll reported them, so this is the nearest time to their arrival
        const uint64_t now = nowNs();
        const ssize_t got = recv(c.fd, buffer.data(), buffer.size(), 0);
        if(got > 0) {
            const bool ok = c.scanner.feed(buffer.data(), static_cast<size_t>(got), [&](const Reply& reply) {
                recordReply(c, reply, now);
            });
            if(!ok) {
                result_.protocolErrors++;
                markDead(c);
            }
        } else if(got == 0 || (errno != EAGAIN && errno != EWOULDBLOCK && errno != EINTR)) {
            markDead(c);
        }
    }

    void recordReply(Conn& c, const Reply& reply, uint64_t now) {
        if(c.dead) return;
        if(c.inFlight.empty()) {         // a reply to a request not yet fully sent
            result_.protocolErrors++;
            markDead(c);
            return;
        }
        const InFlight request = c.inFlight.pop();
        c.replied++;
        outstanding_--;
        if(reply.kind == ReplyKind::Error) result_.errors++;
        if(!span_.contains(request.due)) return;

        const uint64_t due = startNs_ + request.due;
        const uint64_t latency = now > due ? now - due : 0;
        result_.intended.add(latency);
        result_.actual.add(now > request.sent ? now - request.sent : 0);
        result_.recorded++;

        const Verdict verdict = judge(reply, request.isSet, plan_.config().valueSize, latency, deadlineNs_);
        c.ledger.answered(verdict);
        const size_t window = span_.windowOf(request.due);
        if(verdict == Verdict::Good) result_.windowGood[window]++;
        result_.windowMax[window] = std::max(result_.windowMax[window], latency);
    }

    void markDead(Conn& c) {
        c.dead = true;
        result_.lost++;
        outstanding_ -= c.scheduled - c.replied;
        epoll_ctl(epoll_, EPOLL_CTL_DEL, c.fd, nullptr);
    }

    void control(Conn& c, int operation, uint32_t events) {
        epoll_event ev{};
        ev.events = events;
        ev.data.ptr = &c;
        epoll_ctl(epoll_, operation, c.fd, &ev);
    }

    const Config& config_;
    const ClassPlan& plan_;
    std::vector<Conn>& conns_;
    uint64_t startNs_;
    RequestBuilder builder_;
    MeasuredSpan span_;
    Schedule schedule_;
    uint64_t deadlineNs_;
    uint64_t outstanding_ = 0;
    int epoll_ = -1;
    Result result_;
};

int connectTo(const Config& config, const std::string& port) {
    addrinfo hints{};
    hints.ai_family = AF_UNSPEC;
    hints.ai_socktype = SOCK_STREAM;
    addrinfo* found = nullptr;
    if(getaddrinfo(config.host.c_str(), port.c_str(), &hints, &found) != 0) return -1;
    int fd = -1;
    for(addrinfo* a = found; a != nullptr; a = a->ai_next) {
        fd = socket(a->ai_family, a->ai_socktype, a->ai_protocol);
        if(fd < 0) continue;
        if(connect(fd, a->ai_addr, a->ai_addrlen) == 0) break;
        close(fd);
        fd = -1;
    }
    freeaddrinfo(found);
    if(fd >= 0) {
        int on = 1;
        setsockopt(fd, IPPROTO_TCP, TCP_NODELAY, &on, sizeof(on));
    }
    return fd;
}

// Writes every key of one class and instance once, in batches, so that GETs find values
// of the real size.
bool prefillInstance(const Config& config, const ClassConfig& traffic, size_t instance) {
    const int fd = connectTo(config, config.ports[instance]);
    if(fd < 0) return false;
    const uint64_t instances = config.ports.size();
    RequestBuilder builder(traffic);
    // Large values go in smaller batches: about a megabyte at most
    const uint64_t perBatch = std::max<uint64_t>(1, std::min<uint64_t>(1000, (1 << 20) / (traffic.valueSize + 64)));
    ReplyScanner scanner;
    std::string one, batch;
    std::vector<char> buffer(64 * 1024);
    bool ok = true;
    for(uint64_t key = instance; key < traffic.keys && ok;) {
        batch.clear();
        uint64_t count = 0;
        for(; count < perBatch && key < traffic.keys; count++, key += instances) {
            builder.buildSet(one, key);
            batch += one;
        }
        size_t offset = 0;
        while(offset < batch.size()) {
            const ssize_t w = send(fd, batch.data() + offset, batch.size() - offset, MSG_NOSIGNAL);
            if(w <= 0) { ok = false; break; }
            offset += static_cast<size_t>(w);
        }
        uint64_t replies = 0;
        while(ok && replies < count) {
            const ssize_t got = recv(fd, buffer.data(), buffer.size(), 0);
            if(got <= 0) { ok = false; break; }
            ok = scanner.feed(buffer.data(), static_cast<size_t>(got), [&](const Reply& reply) {
                replies++;
                if(reply.kind == ReplyKind::Error) ok = false;
            }) && ok;
        }
    }
    close(fd);
    return ok;
}

bool prefill(const Config& config) {
    for(const ClassConfig& traffic : config.classes) {
        if(traffic.setRatio >= 1.0) continue;      // nothing reads
        for(size_t instance = 0; instance < config.ports.size(); instance++) {
            if(!prefillInstance(config, traffic, instance)) return false;
        }
    }
    return true;
}

std::string formatNs(uint64_t ns) {
    char text[32];
    if(ns < 1000) std::snprintf(text, sizeof(text), "%llu ns", static_cast<unsigned long long>(ns));
    else if(ns < 1000000) std::snprintf(text, sizeof(text), "%.1f us", static_cast<double>(ns) / 1e3);
    else if(ns < 1000000000) std::snprintf(text, sizeof(text), "%.2f ms", static_cast<double>(ns) / 1e6);
    else std::snprintf(text, sizeof(text), "%.3f s", static_cast<double>(ns) / 1e9);
    return text;
}

std::string percentileName(uint32_t ppm) {
    char text[16];
    if(ppm % 10000 == 0) std::snprintf(text, sizeof(text), "p%u", ppm / 10000);
    else if(ppm % 1000 == 0) std::snprintf(text, sizeof(text), "p%.1f", ppm / 10000.0);
    else std::snprintf(text, sizeof(text), "p%.2f", ppm / 10000.0);
    return text;
}

const char* statusName(QuantileStatus status) {
    switch(status) {
    case QuantileStatus::Ok: return "ok";
    case QuantileStatus::TooFewSamples: return "too_few_samples";
    case QuantileStatus::Unfinished: return "unfinished";
    case QuantileStatus::ClientLate: return "client_late";
    }
    return "?";
}

std::string describeRefusal(const Quantile& q, uint64_t n) {
    char text[120];
    switch(q.status) {
    case QuantileStatus::TooFewSamples: {
        const uint64_t needed = kMinSamplesAbove * 1000000 / (1000000 - q.ppm);
        std::snprintf(text, sizeof(text), "N/A: needs %llu samples, run has %llu",
                      static_cast<unsigned long long>(needed), static_cast<unsigned long long>(n));
        break;
    }
    case QuantileStatus::Unfinished:
        std::snprintf(text, sizeof(text), "N/A: falls among unanswered requests");
        break;
    case QuantileStatus::ClientLate:
        std::snprintf(text, sizeof(text), "N/A: generator was %s late here, over 1/%llu of the %s measured",
                      formatNs(q.clientLag).c_str(), static_cast<unsigned long long>(kMaxClientLagDivisor),
                      formatNs(q.value).c_str());
        break;
    case QuantileStatus::Ok:
        text[0] = '\0';
        break;
    }
    return text;
}

void writeQuantileJson(FILE* f, const Quantile& q) {
    std::fprintf(f, "{\"name\":\"%s\",\"status\":\"%s\",\"value_ns\":%llu,\"ci_low_ns\":%llu,"
                    "\"ci_high_ns\":%llu,\"client_lag_ns\":%llu,\"samples_above\":%llu,\"windows_above\":%u}",
                 percentileName(q.ppm).c_str(), statusName(q.status),
                 static_cast<unsigned long long>(q.value), static_cast<unsigned long long>(q.ciLow),
                 static_cast<unsigned long long>(q.ciHigh), static_cast<unsigned long long>(q.clientLag),
                 static_cast<unsigned long long>(q.samplesAbove), q.windowsAbove);
}

void writeCounts(FILE* f, const char* name, const std::vector<uint64_t>& counts) {
    std::fprintf(f, "\"%s\":[", name);
    for(size_t i = 0; i < counts.size(); i++) {
        std::fprintf(f, "%s%llu", i > 0 ? "," : "", static_cast<unsigned long long>(counts[i]));
    }
    std::fputc(']', f);
}

// As [bucket, count] pairs, so that runs can be merged exactly later
void writeHistogram(FILE* f, const char* name, const Histogram& histogram) {
    std::fprintf(f, "\"%s\":[", name);
    bool first = true;
    histogram.forEachBucket([&](size_t bucket, uint64_t count) {
        std::fprintf(f, "%s[%zu,%llu]", first ? "" : ",", bucket, static_cast<unsigned long long>(count));
        first = false;
    });
    std::fputc(']', f);
}

void usage() {
    std::fputs(
        "Usage: kosh-loadgen --rate REQ_PER_SEC [options]\n"
        "       kosh-loadgen --class NAME:rate=R,... [--class ...] [options]\n"
        "\n"
        "  --host H         server address (default 127.0.0.1)\n"
        "  --port P         server port (default 6379)\n"
        "  --ports P,P,...  several separate servers: connections are dealt to them in\n"
        "                   turn, and each gets its own share of the keys\n"
        "  --duration S     seconds measured (default 30)\n"
        "  --warmup S       seconds sent but not measured, first (default 2)\n"
        "  --drain S        seconds to wait for late replies (default 10)\n"
        "  --seed N         seed for the arrivals, the keys and the GET/SET mix (default 1)\n"
        "  --deadline-us N  a right reply later than this, from its intended send time,\n"
        "                   counts as late and not as good (default: no deadline)\n"
        "  --no-prefill     don't write every key before starting; a GET that finds\n"
        "                   nothing counts as wrong\n"
        "  --prefill-only   write every key and stop, so that a later run with\n"
        "                   --no-prefill can be measured without the writes\n"
        "  --json PATH      also write the results as JSON\n"
        "\n"
        "Traffic, for the whole run or (in brackets) for one --class, where the\n"
        "options before the brackets are the defaults:\n"
        "  --rate R         requests per second [rate=]\n"
        "  --connections N  connections in all (default 8) [conns=]\n"
        "  --threads N      threads, each spinning on a core (default 1) [threads=]\n"
        "  --keyspace N     distinct keys (default 100000) [keys=]\n"
        "  --value-size N   bytes per value (default 64) [size=]\n"
        "  --set-ratio R    fraction of requests that are SET (default 0.1) [set=]\n"
        "  --arrivals A     constant (evenly spaced, the default) or poisson [arrivals=]\n"
        "  --dist D         uniform (the default) or zipf:S, the key of rank r being\n"
        "                   asked for in proportion to 1/r^S [dist=]\n"
        "  --tag T          keys are {T}:key:N, so one Kosh thread owns them all [tag=]\n"
        "  --steps S:R/...  from second S of the measured part, the rate is R [steps=]\n"
        "  --shift-at S     at second S of the measured part, the Zipf ranks move on by\n"
        "  --shift-by K     K keys, so other keys are hot [shift-at=, shift-by=]\n"
        "Classes need different tags, so that they don't share keys.\n"
        "\n"
        "Exit status: 0 ok, 1 bad arguments, 2 can't connect or protocol error,\n"
        "             3 finished but with error replies or unanswered requests\n", stderr);
}

bool parseUint(const char* text, uint64_t& out) {
    char* end = nullptr;
    errno = 0;
    if(*text < '0' || *text > '9') return false;
    out = std::strtoull(text, &end, 10);
    return errno == 0 && *end == '\0';
}

bool parseDouble(const std::string& text, double low, double high, double& out) {
    char* end = nullptr;
    out = std::strtod(text.c_str(), &end);
    return !text.empty() && *end == '\0' && out >= low && out <= high;
}

std::vector<std::string> split(const std::string& text, char separator) {
    std::vector<std::string> parts;
    std::stringstream list(text);
    for(std::string part; std::getline(list, part, separator);) parts.push_back(part);
    return parts;
}

// Names go into keys and into the JSON as they are
bool isName(const std::string& text) {
    return !text.empty() && text.size() <= 32 && text.find_first_not_of(
        "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-") == std::string::npos;
}

// "10:5000/20:1000": from second 10 the rate is 5000, from second 20 it is 1000
bool parseSteps(const std::string& text, ClassConfig& c) {
    c.steps.clear();
    for(const std::string& part : split(text, '/')) {
        const size_t colon = part.find(':');
        uint64_t second = 0, rate = 0;
        if(colon == std::string::npos || !parseUint(part.substr(0, colon).c_str(), second) ||
           !parseUint(part.substr(colon + 1).c_str(), rate) || rate > 1000000000) return false;
        if(!c.steps.empty() && second <= c.steps.back().first) return false;
        c.steps.emplace_back(second, rate);
    }
    return !c.steps.empty();
}

// One traffic option, by the name it has inside --class
bool setTrafficOption(ClassConfig& c, const std::string& name, const std::string& value) {
    const char* text = value.c_str();
    if(name == "rate") return parseUint(text, c.rate);
    if(name == "conns") return parseUint(text, c.connections);
    if(name == "threads") return parseUint(text, c.threads);
    if(name == "keys") return parseUint(text, c.keys);
    if(name == "size") return parseUint(text, c.valueSize);
    if(name == "set") return parseDouble(value, 0.0, 1.0, c.setRatio);
    if(name == "arrivals") {
        c.poisson = value == "poisson";
        return c.poisson || value == "constant";
    }
    if(name == "dist") {
        c.zipf = value.compare(0, 5, "zipf:") == 0;
        return c.zipf ? parseDouble(value.substr(5), 0.0, 10.0, c.zipfS) : value == "uniform";
    }
    if(name == "tag") { c.tag = value; return isName(value); }
    if(name == "steps") return parseSteps(value, c);
    if(name == "shift-at") return parseUint(text, c.shiftAt);
    if(name == "shift-by") return parseUint(text, c.shiftBy) && c.shiftBy > 0;
    return false;
}

// "small:rate=1000,conns=8,dist=zipf:0.99"
bool parseClass(const std::string& text, const ClassConfig& defaults, ClassConfig& c) {
    const size_t colon = text.find(':');
    c = defaults;
    c.name = text.substr(0, colon);
    if(!isName(c.name)) return false;
    if(colon == std::string::npos) return true;
    for(const std::string& option : split(text.substr(colon + 1), ',')) {
        const size_t equals = option.find('=');
        if(equals == std::string::npos || !setTrafficOption(c, option.substr(0, equals), option.substr(equals + 1))) return false;
    }
    return true;
}

// Why these options can't be run together, or an empty string
std::string problemWith(const Config& config) {
    if(config.prefillOnly && !config.prefill) return "--prefill-only and --no-prefill leave nothing to do";
    if(config.duration < 1 || config.duration > 86400 || config.warmup > 86400 || config.drain > 86400) return "a bad duration";
    const uint64_t instances = config.ports.size();
    for(size_t i = 0; i < config.classes.size(); i++) {
        const ClassConfig& c = config.classes[i];
        if(c.rate < 1 || c.rate > 1000000000) return "--rate must be from 1 to 1000000000";
        if(c.connections < 1 || c.threads < 1 || c.threads > c.connections) return "each thread needs a connection";
        if(c.connections < instances) return "each server needs a connection";
        if(c.keys < instances || c.keys > UINT32_MAX) return "each server needs a key, and 4294967295 is the most";
        for(const auto& step : c.steps) {
            if(step.first >= config.duration) return "a step after the end of the run";
        }
        if((c.shiftAt > 0) != (c.shiftBy > 0)) return "--shift-at and --shift-by go together";
        if(c.shiftBy > 0 && (!c.zipf || c.shiftBy >= c.keys || c.shiftAt >= config.duration)) {
            return "a shift needs --dist zipf, fewer places than keys, and a time within the run";
        }
        // Evenly spaced requests give every server the same rate
        if(c.zipf && instances > 1 && !c.poisson) return "--dist zipf over several servers needs --arrivals poisson";
        for(size_t j = 0; j < i; j++) {
            if(config.classes[j].name == c.name) return "two classes with one name";
            if(config.classes[j].tag == c.tag) return "two classes would share their keys: give them different tags";
        }
    }
    return "";
}

bool parseArgs(int argc, char** argv, Config& config) {
    static const std::pair<const char*, const char*> kTraffic[] = {
        {"--rate", "rate"}, {"--connections", "conns"}, {"--threads", "threads"}, {"--keyspace", "keys"},
        {"--value-size", "size"}, {"--set-ratio", "set"}, {"--arrivals", "arrivals"}, {"--dist", "dist"},
        {"--tag", "tag"}, {"--steps", "steps"}, {"--shift-at", "shift-at"}, {"--shift-by", "shift-by"}};
    ClassConfig defaults;
    std::vector<std::string> classes;
    for(int i = 1; i < argc; i++) {
        const std::string name = argv[i];
        if(name == "--no-prefill") { config.prefill = false; continue; }
        if(name == "--prefill-only") { config.prefillOnly = true; continue; }
        if(i + 1 >= argc) return false;
        const char* value = argv[++i];
        bool ok = true;
        const auto* traffic = std::find_if(std::begin(kTraffic), std::end(kTraffic),
                                           [&](const auto& option) { return name == option.first; });
        if(traffic != std::end(kTraffic)) ok = setTrafficOption(defaults, traffic->second, value);
        else if(name == "--class") classes.push_back(value);
        else if(name == "--host") config.host = value;
        else if(name == "--port") { config.port = value; config.ports.clear(); }
        else if(name == "--ports") {
            config.port = value;
            config.ports = split(value, ',');
            ok = !config.ports.empty();
        }
        else if(name == "--duration") ok = parseUint(value, config.duration);
        else if(name == "--warmup") ok = parseUint(value, config.warmup);
        else if(name == "--drain") ok = parseUint(value, config.drain);
        else if(name == "--seed") ok = parseUint(value, config.seed);
        else if(name == "--deadline-us") {
            ok = parseUint(value, config.deadlineUs) && config.deadlineUs >= 1 && config.deadlineUs <= 86400000000;
        }
        else if(name == "--json") config.jsonPath = value;
        else ok = false;
        if(!ok) {
            std::fprintf(stderr, "kosh-loadgen: bad option %s %s\n", name.c_str(), value);
            return false;
        }
    }
    if(config.ports.empty()) config.ports.push_back(config.port);
    if(classes.empty()) config.classes.push_back(defaults);
    for(const std::string& text : classes) {
        ClassConfig c;
        if(!parseClass(text, defaults, c)) {
            std::fprintf(stderr, "kosh-loadgen: bad --class %s\n", text.c_str());
            return false;
        }
        config.classes.push_back(c);
    }
    const std::string problem = problemWith(config);
    if(!problem.empty()) std::fprintf(stderr, "kosh-loadgen: %s\n", problem.c_str());
    return problem.empty();
}

unsigned long long ull(uint64_t value) { return value; }

struct Percentiles {
    std::vector<Quantile> intended;
    std::vector<Quantile> actual;
};

Percentiles percentilesOf(const Result& r) {
    static const uint32_t kPercentiles[] = {500000, 900000, 990000, 999000, 999900};
    const uint64_t unfinished = r.scheduledMeasured - r.recorded;
    Percentiles p;
    for(uint32_t ppm : kPercentiles) {
        p.intended.push_back(computeQuantile(r.intended, unfinished, ppm, &r.lag, r.windowMax));
        p.actual.push_back(computeQuantile(r.actual, unfinished, ppm, nullptr, {}));
    }
    return p;
}

std::string describeTraffic(const ClassConfig& c) {
    char text[160];
    std::snprintf(text, sizeof(text), "target %llu req/s, %llu connections, %llu thread(s)",
                  ull(c.rate), ull(c.connections), ull(c.threads));
    return text;
}

void printResult(const Config& config, const Result& r) {
    const uint64_t n = r.scheduledMeasured;
    const uint64_t unfinished = n - r.recorded;
    std::printf("requests: %llu scheduled, %llu answered, %llu error replies, %llu unanswered, "
                "%llu connections lost\n", ull(n), ull(r.recorded), ull(r.errors), ull(unfinished), ull(r.lost));
    const Outcomes& o = r.outcomes;
    std::printf("outcomes: %llu good, %llu late, %llu wrong, %llu server errors, %llu never sent, "
                "%llu no reply, %llu connection lost", ull(o.good), ull(o.late), ull(o.wrong), ull(o.serverError),
                ull(o.neverSent), ull(o.noReply), ull(o.connectionLost));
    if(config.deadlineUs > 0) std::printf("  (deadline %s)\n", formatNs(config.deadlineUs * 1000).c_str());
    else std::printf("  (no deadline)\n");

    const Percentiles p = percentilesOf(r);
    std::printf("\nlatency from the intended send time (what a client waited):\n");
    bool oneBurst = false;
    for(const Quantile& q : p.intended) {
        if(q.status == QuantileStatus::Ok) {
            std::printf("  %-7s %-11s 95%% CI [%s, %s]  in %u of %llu s%s\n",
                        percentileName(q.ppm).c_str(), formatNs(q.value).c_str(),
                        formatNs(q.ciLow).c_str(), formatNs(q.ciHigh).c_str(), q.windowsAbove,
                        ull(config.duration), q.windowsAbove == 1 ? "  *" : "");
            oneBurst = oneBurst || q.windowsAbove == 1;
        } else {
            std::printf("  %-7s %s\n", percentileName(q.ppm).c_str(), describeRefusal(q, n).c_str());
        }
    }
    std::printf("  %-7s %s%s\n", "max", unfinished > 0 ? "over " : "", formatNs(r.intended.max()).c_str());
    if(oneBurst) std::printf("  * one second produced all of this tail: a single event, so the run can't say how often it recurs\n");

    std::printf("\nlatency from the moment the kernel took the request (what a send-timed tool reports):\n");
    for(const Quantile& q : p.actual) {
        std::printf("  %-7s %s\n", percentileName(q.ppm).c_str(),
                    q.status == QuantileStatus::Ok ? formatNs(q.value).c_str() : "N/A");
    }
    std::printf("  %-7s %s\n", "max", formatNs(r.actual.max()).c_str());

    std::printf("\ngenerator's own lateness: p50 %s, p99 %s, max %s\n",
                formatNs(r.lag.valueAtRank(rankOf(500000, r.lag.count()))).c_str(),
                formatNs(r.lag.valueAtRank(rankOf(990000, r.lag.count()))).c_str(),
                formatNs(r.lag.max()).c_str());
    if(r.protocolErrors > 0) std::printf("protocol errors: %llu\n", ull(r.protocolErrors));
}

// The measurements of one class, or of all together: fields without braces
void writeResultJson(FILE* f, const Result& r) {
    std::fprintf(f, "\"scheduled\":%llu,\"answered\":%llu,\"errors\":%llu,\"unanswered\":%llu,"
                    "\"connections_lost\":%llu,\"protocol_errors\":%llu,\"max_ns\":%llu,\"actual_max_ns\":%llu,"
                    "\"lag_max_ns\":%llu",
                 ull(r.scheduledMeasured), ull(r.recorded), ull(r.errors), ull(r.scheduledMeasured - r.recorded),
                 ull(r.lost), ull(r.protocolErrors), ull(r.intended.max()), ull(r.actual.max()), ull(r.lag.max()));
    const Percentiles p = percentilesOf(r);
    auto writeRows = [f](const char* name, const std::vector<Quantile>& rows) {
        std::fprintf(f, ",\"%s\":[", name);
        for(size_t i = 0; i < rows.size(); i++) {
            if(i > 0) std::fputc(',', f);
            writeQuantileJson(f, rows[i]);
        }
        std::fputc(']', f);
    };
    writeRows("intended", p.intended);
    writeRows("actual", p.actual);
    const Outcomes& o = r.outcomes;
    std::fprintf(f, ",\"outcomes\":{\"good\":%llu,\"late\":%llu,\"wrong\":%llu,\"server_error\":%llu,"
                    "\"never_sent\":%llu,\"no_reply\":%llu,\"connection_lost\":%llu},\"windows\":{",
                 ull(o.good), ull(o.late), ull(o.wrong), ull(o.serverError),
                 ull(o.neverSent), ull(o.noReply), ull(o.connectionLost));
    writeCounts(f, "scheduled", r.windowScheduled);
    std::fputc(',', f);
    writeCounts(f, "good", r.windowGood);
    // A bucket's value is Histogram::upperEdge, with this many sub-bucket bits
    std::fprintf(f, "},\"histograms\":{\"sub_bits\":%u,", Histogram::kSubBits);
    writeHistogram(f, "intended", r.intended);
    std::fputc(',', f);
    writeHistogram(f, "actual", r.actual);
    std::fputc(',', f);
    writeHistogram(f, "lag", r.lag);
    std::fputc('}', f);
}

// What was sent to each server and to the 20 hottest keys, next to what the
// distribution says it should have been
void writeTrafficJson(FILE* f, const Config& config, const ClassPlan& plan, const Result& r) {
    const size_t phases = plan.config().shiftBy > 0 ? 2 : 1;
    std::vector<uint64_t> sent(config.ports.size(), 0);
    for(size_t key = 0; key < r.sentPerKey.size(); key++) sent[key % sent.size()] += r.sentPerKey[key];
    std::fputs("\"instances\":[", f);
    for(size_t i = 0; i < sent.size(); i++) {
        double expected = 0.0;
        for(size_t phase = 0; phase < phases; phase++) {
            expected += static_cast<double>(r.sentPerPhase[phase]) * plan.keys().shareOf(i, phase);
        }
        std::fprintf(f, "%s{\"port\":\"%s\",\"sent\":%llu,\"expected\":%.1f}", i > 0 ? "," : "",
                     config.ports[i].c_str(), ull(sent[i]), expected);
    }

    std::vector<double> expected(r.sentPerKey.size(), 0.0);
    for(size_t phase = 0; phase < phases; phase++) {
        plan.keys().forEachKey(phase, [&](uint64_t key, double probability) {
            expected[key] += static_cast<double>(r.sentPerPhase[phase]) * probability;
        });
    }
    std::vector<uint64_t> top(r.sentPerKey.size());
    for(size_t i = 0; i < top.size(); i++) top[i] = i;
    const size_t shown = std::min<size_t>(20, top.size());
    std::partial_sort(top.begin(), top.begin() + static_cast<std::ptrdiff_t>(shown), top.end(),
                      [&](uint64_t a, uint64_t b) {
        return r.sentPerKey[a] != r.sentPerKey[b] ? r.sentPerKey[a] > r.sentPerKey[b] : a < b;
    });
    const RequestBuilder names(plan.config());
    std::fputs("],\"top_keys\":[", f);
    for(size_t i = 0; i < shown; i++) {
        std::fprintf(f, "%s{\"key\":\"%s\",\"sent\":%llu,\"expected\":%.1f}", i > 0 ? "," : "",
                     names.keyName(top[i]).c_str(), ull(r.sentPerKey[top[i]]), expected[top[i]]);
    }
    std::fputc(']', f);
}

void writeClassJson(FILE* f, const Config& config, const ClassPlan& plan, const Result& r) {
    const ClassConfig& c = plan.config();
    std::fprintf(f, "{\"name\":\"%s\",\"rate\":%llu,\"connections\":%llu,\"threads\":%llu,\"keys\":%llu,"
                    "\"value_size\":%llu,\"set_ratio\":%g,\"arrivals\":\"%s\",\"zipf_s\":",
                 c.name.c_str(), ull(c.rate), ull(c.connections), ull(c.threads), ull(c.keys), ull(c.valueSize),
                 c.setRatio, c.poisson ? "poisson" : "constant");
    if(c.zipf) std::fprintf(f, "%g", c.zipfS);
    else std::fputs("null", f);
    std::fprintf(f, ",\"tag\":\"%s\",\"steps\":[", c.tag.c_str());
    for(size_t i = 0; i < c.steps.size(); i++) {
        std::fprintf(f, "%s[%llu,%llu]", i > 0 ? "," : "", ull(c.steps[i].first), ull(c.steps[i].second));
    }
    std::fprintf(f, "],\"shift_at_s\":%llu,\"shift_by\":%llu,", ull(c.shiftAt), ull(c.shiftBy));
    writeResultJson(f, r);
    std::fputc(',', f);
    writeTrafficJson(f, config, plan, r);
    std::fputc('}', f);
}

} // namespace

int main(int argc, char** argv) {
    Config config;
    if(!parseArgs(argc, argv, config)) {
        usage();
        return 1;
    }
    std::signal(SIGPIPE, SIG_IGN);

    if(config.prefill && !prefill(config)) {
        std::fprintf(stderr, "kosh-loadgen: prefill failed at %s:%s\n", config.host.c_str(), config.port.c_str());
        return 2;
    }
    if(config.prefillOnly) return 0;

    std::vector<ClassPlan> plans;
    for(size_t i = 0; i < config.classes.size(); i++) {
        plans.emplace_back(config.classes[i], i, config.seed, config.ports.size(), config.warmup * kNsPerSec);
    }

    // Every thread belongs to one class. The connections and the plans stay
    // where they are from here on: the workers point to them.
    std::vector<size_t> classOf;
    std::vector<std::vector<Conn>> perThread;
    for(size_t k = 0; k < plans.size(); k++) {
        const ClassConfig& c = plans[k].config();
        const size_t firstThread = perThread.size();
        perThread.resize(firstThread + c.threads);
        classOf.resize(perThread.size(), k);
        const auto dealt = dealConnections(c.connections, c.threads, config.ports.size());
        std::vector<size_t> threadOf(c.connections);
        for(size_t t = 0; t < dealt.size(); t++) {
            for(uint64_t i : dealt[t]) threadOf[i] = firstThread + t;
        }
        for(uint64_t i = 0; i < c.connections; i++) {
            Conn& conn = perThread[threadOf[i]].emplace_back(plans[k], i);
            conn.fd = connectTo(config, config.ports[plans[k].instanceOf(i)]);
            if(conn.fd < 0 || fcntl(conn.fd, F_SETFL, O_NONBLOCK) < 0) {
                std::fprintf(stderr, "kosh-loadgen: can't connect to %s:%s\n", config.host.c_str(), config.port.c_str());
                return 2;
            }
        }
    }

    const uint64_t startNs = nowNs() + 100000000;    // 100 ms for the threads to start
    std::vector<Worker> workers;
    workers.reserve(perThread.size());
    for(size_t t = 0; t < perThread.size(); t++) {
        workers.emplace_back(config, plans[classOf[t]], perThread[t], startNs);
    }
    std::vector<std::thread> threads;
    for(Worker& w : workers) threads.emplace_back([&w] { w.run(); });
    for(std::thread& t : threads) t.join();
    for(auto& conns : perThread) {
        for(Conn& c : conns) close(c.fd);
    }

    std::vector<Result> results(plans.size(), Result(config.duration));
    for(size_t t = 0; t < workers.size(); t++) results[classOf[t]].add(workers[t].result());
    Result all(config.duration);
    uint64_t totalRate = 0;
    for(size_t k = 0; k < plans.size(); k++) {
        all.add(results[k]);
        totalRate += plans[k].config().rate;
    }

    std::printf("kosh-loadgen  %s:%s  ", config.host.c_str(), config.port.c_str());
    if(plans.size() == 1) std::printf("%s, ", describeTraffic(plans[0].config()).c_str());
    std::printf("%llu s measured after %llu s warm-up", ull(config.duration), ull(config.warmup));
    if(plans.size() == 1) std::printf(", %.0f%% SET", plans[0].config().setRatio * 100.0);
    std::printf("\n");
    for(size_t k = 0; k < plans.size(); k++) {
        const ClassConfig& c = plans[k].config();
        if(plans.size() > 1) {
            std::printf("\n== %s: %s, %llu-byte values, %.0f%% SET\n", c.name.c_str(), describeTraffic(c).c_str(),
                        ull(c.valueSize), c.setRatio * 100.0);
        }
        printResult(config, results[k]);
    }

    if(!config.jsonPath.empty()) {
        FILE* f = std::fopen(config.jsonPath.c_str(), "w");
        if(f == nullptr) {
            std::fprintf(stderr, "kosh-loadgen: can't write %s\n", config.jsonPath.c_str());
            return 1;
        }
        std::fprintf(f, "{\"schema_version\":2,\"rate\":%llu,\"duration_s\":%llu,\"warmup_s\":%llu,\"seed\":%llu,"
                        "\"deadline_us\":", ull(totalRate), ull(config.duration), ull(config.warmup), ull(config.seed));
        if(config.deadlineUs > 0) std::fprintf(f, "%llu,", ull(config.deadlineUs));
        else std::fputs("null,", f);
        // On the machine's monotonic clock, so that samples of the server taken
        // by another program (/proc) can be matched to the measured seconds
        std::fprintf(f, "\"measured_from_ns\":%llu,", ull(startNs + config.warmup * kNsPerSec));
        writeResultJson(f, all);
        std::fputs(",\"classes\":[", f);
        for(size_t k = 0; k < plans.size(); k++) {
            if(k > 0) std::fputc(',', f);
            writeClassJson(f, config, plans[k], results[k]);
        }
        std::fputs("]}\n", f);
        std::fclose(f);
    }

    if(all.protocolErrors > 0) return 2;
    if(all.errors > 0 || all.scheduledMeasured > all.recorded || all.lost > 0) return 3;
    return 0;
}
