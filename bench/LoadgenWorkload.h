// What kosh-loadgen sends, and when: decided before the run from the seed
// alone, so the same command line makes the same requests whatever the server
// or the sockets do.
//
// RandomStream   random numbers looked up by position, not drawn in order
// RateProfile    a rate that changes at given times, and its inverse
// Arrivals       when one connection's requests are due
// Schedule       the next one due among a thread's connections
// KeyChooser     which key: uniform or Zipf, over one or several servers
// ClassPlan      one traffic class: ties the above together
// dealConnections  which of a class's threads serves which connection

#pragma once

#include "LoadgenCore.h"

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <string>
#include <utility>
#include <vector>

namespace loadgen {

// SplitMix64's step and finalizer
inline uint64_t mix64(uint64_t x) {
    x += 0x9e3779b97f4a7c15u;
    x = (x ^ (x >> 30)) * 0xbf58476d1ce4e5b9u;
    x = (x ^ (x >> 27)) * 0x94d049bb133111ebu;
    return x ^ (x >> 31);
}

enum class Draw : uint64_t { Gap, Operation, Key };

// One connection's random numbers, each a function of (seed, class, connection,
// request, purpose). A generator drawn from in order would hand out different
// keys whenever a full socket changed the order of the sends.
class RandomStream {
public:
    RandomStream(uint64_t seed, uint64_t trafficClass, uint64_t connection)
        : base_(mix64(mix64(mix64(seed) + trafficClass) + connection)) {}

    uint64_t bits(uint64_t request, Draw purpose) const {
        return mix64(base_ ^ mix64(request * 4 + static_cast<uint64_t>(purpose)));
    }
    double unit(uint64_t request, Draw purpose) const { return toUnit(bits(request, purpose)); }

    // 53 random bits as a number in [0, 1)
    static double toUnit(uint64_t bits) { return static_cast<double>(bits >> 11) * 0x1.0p-53; }

private:
    uint64_t base_;
};

// A rate that stays constant between given times. A stream with a varying rate
// is made by generating it at rate 1 and stretching time: the arrival with
// `units` expected arrivals before it comes when the rate has added up to that.
// For a Poisson stream this is exact, not an approximation.
class RateProfile {
public:
    // `changes`: (from this time in ns, requests per second), the first at 0
    explicit RateProfile(const std::vector<std::pair<uint64_t, double>>& changes) {
        double units = 0.0;
        for(size_t i = 0; i < changes.size(); i++) {
            if(i > 0) {
                units += changes[i - 1].second * static_cast<double>(changes[i].first - changes[i - 1].first) / 1e9;
            }
            segments_.push_back({changes[i].first, changes[i].second, units});
        }
    }

    // `segment` is the caller's place, starting at 0: `units` never decreases
    uint64_t timeOf(double units, size_t& segment) const {
        while(segment + 1 < segments_.size() && segments_[segment + 1].unitsBefore <= units) segment++;
        const Segment& s = segments_[segment];
        if(s.perSecond <= 0.0) return UINT64_MAX;      // nothing more, ever
        const double ns = (units - s.unitsBefore) / s.perSecond * 1e9;
        return ns < 1e18 ? s.start + static_cast<uint64_t>(ns) : UINT64_MAX;
    }

private:
    struct Segment {
        uint64_t start;
        double perSecond;
        double unitsBefore;
    };
    std::vector<Segment> segments_;
};

// The due times of one connection's requests, in ns after the start.
class Arrivals {
public:
    // Evenly spaced over the whole class: connection i of C takes requests i,
    // i+C, i+2C, ... With one rate throughout, the time is computed in integers.
    static Arrivals constant(uint64_t index, uint64_t connections, uint64_t rate, RateProfile profile, bool oneRate) {
        Arrivals a(std::move(profile));
        a.n_ = index;
        a.step_ = connections;
        a.rate_ = oneRate ? rate : 0;
        a.update();
        return a;
    }

    // Independent of the other connections, at this connection's own rate.
    // Poisson streams added together are again Poisson, at the total rate.
    static Arrivals poisson(const RandomStream& random, RateProfile profile) {
        Arrivals a(std::move(profile));
        a.poisson_ = true;
        a.random_ = random;
        a.units_ = a.gap(0);
        a.update();
        return a;
    }

    uint64_t due() const { return due_; }

    void advance() {
        k_++;
        if(poisson_) units_ += gap(k_);
        else n_ += step_;
        update();
    }

private:
    explicit Arrivals(RateProfile profile) : profile_(std::move(profile)) {}

    double gap(uint64_t request) const { return -std::log1p(-random_.unit(request, Draw::Gap)); }

    void update() {
        if(poisson_) due_ = profile_.timeOf(units_, segment_);
        else if(rate_ > 0) due_ = intendedNs(n_, rate_);
        else due_ = profile_.timeOf(static_cast<double>(n_), segment_);
    }

    RateProfile profile_;
    RandomStream random_{0, 0, 0};
    bool poisson_ = false;
    uint64_t k_ = 0;           // this connection's request number
    uint64_t n_ = 0;           // constant: the class's request number
    uint64_t step_ = 0;
    uint64_t rate_ = 0;
    double units_ = 0.0;       // Poisson: the sum of the gaps, at rate 1
    size_t segment_ = 0;
    uint64_t due_ = 0;
};

// The next request due among one thread's connections: a heap on their next
// due times. Requests that are due and not yet sent need no memory.
class Schedule {
public:
    Schedule(std::vector<Arrivals> arrivals, uint64_t endNs) : arrivals_(std::move(arrivals)), endNs_(endNs) {
        for(size_t i = 0; i < arrivals_.size(); i++) heap_.push_back({arrivals_[i].due(), i});
        std::sort(heap_.begin(), heap_.end(), before);
    }

    bool done() const { return heap_[0].due >= endNs_; }
    uint64_t nextDue() const { return heap_[0].due; }

    // Moves past the next request; returns the position of its connection
    size_t take() {
        const size_t taken = heap_[0].position;
        arrivals_[taken].advance();
        const Entry moved{arrivals_[taken].due(), taken};
        size_t hole = 0;
        while(true) {
            size_t child = 2 * hole + 1;
            if(child >= heap_.size()) break;
            if(child + 1 < heap_.size() && before(heap_[child + 1], heap_[child])) child++;
            if(!before(heap_[child], moved)) break;
            heap_[hole] = heap_[child];
            hole = child;
        }
        heap_[hole] = moved;
        return taken;
    }

private:
    struct Entry {
        uint64_t due;
        size_t position;
    };
    static bool before(const Entry& a, const Entry& b) {
        return a.due != b.due ? a.due < b.due : a.position < b.position;
    }
    std::vector<Arrivals> arrivals_;
    std::vector<Entry> heap_;
    uint64_t endNs_;
};

// Picks keys 0..keys-1. Key k belongs to server k % instances, as with a client
// that shards its keys itself.
//
// Zipf: the key of rank r (from 1) has weight 1/r^s. Which key gets which rank
// is a random shuffle: in rank order, the hottest keys would be neighbours and
// spread evenly over the servers by accident. Phase 1 is the traffic after the
// hot set has moved: every rank goes to the key `shiftBy` places further on.
class KeyChooser {
public:
    static KeyChooser uniform(uint64_t keys, uint64_t instances) { return KeyChooser(keys, instances); }

    static KeyChooser zipf(uint64_t keys, uint64_t instances, double s, uint64_t shiftBy, const RandomStream& random) {
        KeyChooser c(keys, instances);
        std::vector<uint32_t> order(keys);
        for(uint64_t i = 0; i < keys; i++) order[i] = static_cast<uint32_t>(i);
        for(uint64_t i = keys - 1; i > 0; i--) std::swap(order[i], order[scale(random.bits(i, Draw::Key), i + 1)]);

        for(size_t phase = 0; phase < (shiftBy > 0 ? 2u : 1u); phase++) {
            std::vector<Table> tables(instances);
            double total = 0.0;
            for(uint64_t rank = 0; rank < keys; rank++) {
                const double weight = std::pow(static_cast<double>(rank + 1), -s);
                const uint32_t key = order[(rank + phase * shiftBy) % keys];
                Table& t = tables[key % instances];
                t.keys.push_back(key);
                t.cumulative.push_back((t.cumulative.empty() ? 0.0 : t.cumulative.back()) + weight);
                total += weight;
            }
            c.phases_.push_back(std::move(tables));
            c.totals_.push_back(total);
        }
        return c;
    }

    uint64_t keyFor(uint64_t instance, size_t phase, uint64_t bits) const {
        if(phases_.empty()) return scale(bits, keys_ / instances_) * instances_ + instance;
        const Table& t = phases_[phase][instance];
        const double at = RandomStream::toUnit(bits) * t.cumulative.back();
        const auto found = std::upper_bound(t.cumulative.begin(), t.cumulative.end(), at);
        const auto last = t.keys.size() - 1;
        return t.keys[std::min(static_cast<size_t>(found - t.cumulative.begin()), last)];
    }

    // The part of the class's traffic that is for this server's keys
    double shareOf(uint64_t instance, size_t phase) const {
        if(phases_.empty()) return 1.0 / static_cast<double>(instances_);
        return phases_[phase][instance].cumulative.back() / totals_[phase];
    }

    // Calls visit(key, probability) for every key that can be picked
    template<typename Visit>
    void forEachKey(size_t phase, Visit&& visit) const {
        if(phases_.empty()) {
            const uint64_t used = keys_ / instances_ * instances_;
            for(uint64_t key = 0; key < used; key++) visit(key, 1.0 / static_cast<double>(used));
            return;
        }
        for(const Table& t : phases_[phase]) {
            for(size_t i = 0; i < t.keys.size(); i++) {
                visit(uint64_t{t.keys[i]}, (t.cumulative[i] - (i > 0 ? t.cumulative[i - 1] : 0.0)) / totals_[phase]);
            }
        }
    }

    uint64_t keys() const { return keys_; }
    uint64_t instances() const { return instances_; }

private:
    struct Table {
        std::vector<uint32_t> keys;          // hottest first
        std::vector<double> cumulative;      // of their weights
    };

    KeyChooser(uint64_t keys, uint64_t instances) : keys_(keys), instances_(instances) {}

    // A number in [0, n) from 64 random bits
    static uint64_t scale(uint64_t bits, uint64_t n) {
        return static_cast<uint64_t>((static_cast<unsigned __int128>(bits) * n) >> 64);
    }

    uint64_t keys_;
    uint64_t instances_;
    std::vector<std::vector<Table>> phases_;   // [phase][instance]; empty for uniform
    std::vector<double> totals_;
};

struct ClassConfig {
    std::string name = "default";
    uint64_t rate = 0;
    uint64_t connections = 8;
    uint64_t threads = 1;
    uint64_t keys = 100000;
    uint64_t valueSize = 64;
    double setRatio = 0.1;
    bool poisson = false;
    bool zipf = false;
    double zipfS = 0.0;
    std::string tag;                                       // keys are {tag}:key:...
    std::vector<std::pair<uint64_t, uint64_t>> steps;      // (second of the measured part, new rate)
    uint64_t shiftAt = 0;                                  // second of the measured part
    uint64_t shiftBy = 0;                                  // 0: the hot set stays
};

struct Request {
    uint64_t due = 0;
    uint64_t key = 0;
    bool isSet = false;
};

// Everything about one class that is fixed before the run. Shared by its
// threads, which only read it.
class ClassPlan {
public:
    ClassPlan(const ClassConfig& config, uint64_t number, uint64_t seed, uint64_t instances, uint64_t warmupNs)
        : config_(config), number_(number), seed_(seed), warmupNs_(warmupNs),
          keys_(config.zipf ? KeyChooser::zipf(config.keys, instances, config.zipfS, config.shiftBy,
                                               RandomStream(seed, number, UINT64_MAX))
                            : KeyChooser::uniform(config.keys, instances)) {}

    const ClassConfig& config() const { return config_; }
    const KeyChooser& keys() const { return keys_; }
    uint64_t instanceOf(uint64_t connection) const { return connection % keys_.instances(); }

    // Which hot set a request belongs to depends on when it is due, not on
    // when it is sent
    size_t phaseOf(uint64_t due) const {
        return config_.shiftBy > 0 && due >= warmupNs_ + config_.shiftAt * 1000000000u ? 1 : 0;
    }

    RandomStream randomOf(uint64_t connection) const { return RandomStream(seed_, number_, connection); }

    // With Poisson arrivals each server's connections send at the rate its keys
    // are asked for. Splitting a Poisson stream by key gives independent Poisson
    // streams, so this is the same traffic as picking a key first and then its
    // server, without a queue between them.
    Arrivals arrivalsOf(uint64_t connection) const {
        if(!config_.poisson) {
            return Arrivals::constant(connection, config_.connections, config_.rate,
                                      RateProfile(changes([](uint64_t) { return 1.0; })), config_.steps.empty());
        }
        const uint64_t instance = instanceOf(connection);
        const uint64_t sharing = (config_.connections + keys_.instances() - 1 - instance) / keys_.instances();
        return Arrivals::poisson(randomOf(connection), RateProfile(changes([&](uint64_t from) {
            return keys_.shareOf(instance, phaseOf(from)) / static_cast<double>(sharing);
        })));
    }

private:
    // The class's rate from each time it changes, multiplied by share(time)
    template<typename Share>
    std::vector<std::pair<uint64_t, double>> changes(Share&& share) const {
        std::vector<uint64_t> times{0};
        for(const auto& step : config_.steps) times.push_back(warmupNs_ + step.first * 1000000000u);
        if(config_.shiftBy > 0) times.push_back(warmupNs_ + config_.shiftAt * 1000000000u);
        std::sort(times.begin(), times.end());
        times.erase(std::unique(times.begin(), times.end()), times.end());

        std::vector<std::pair<uint64_t, double>> result;
        for(uint64_t time : times) {
            uint64_t rate = config_.rate;
            for(const auto& step : config_.steps) {
                if(time >= warmupNs_ + step.first * 1000000000u) rate = step.second;
            }
            result.emplace_back(time, static_cast<double>(rate) * share(time));
        }
        return result;
    }

    ClassConfig config_;
    uint64_t number_;
    uint64_t seed_;
    uint64_t warmupNs_;
    KeyChooser keys_;
};

// Which connections each thread serves. A server's connections go to the threads
// in turn, then the next server's, so every thread has an even part of every
// server. Dealt by number alone, 2 servers and 6 threads give each thread
// connections of one server only. With hot keys, half of the threads then carry
// most of the traffic and are late long before the others.
inline std::vector<std::vector<uint64_t>> dealConnections(uint64_t connections, uint64_t threads, uint64_t instances) {
    std::vector<std::vector<uint64_t>> dealt(threads);
    uint64_t turn = 0;
    for(uint64_t instance = 0; instance < instances; instance++) {
        for(uint64_t i = instance; i < connections; i += instances) dealt[turn++ % threads].push_back(i);
    }
    return dealt;
}

// One connection's requests in order: the same ones every time it is walked.
class RequestStream {
public:
    RequestStream(const ClassPlan& plan, uint64_t connection)
        : plan_(&plan), random_(plan.randomOf(connection)), arrivals_(plan.arrivalsOf(connection)),
          instance_(plan.instanceOf(connection)) {}

    Request next() {
        Request r;
        r.due = arrivals_.due();
        r.isSet = random_.unit(n_, Draw::Operation) < plan_->config().setRatio;
        r.key = plan_->keys().keyFor(instance_, plan_->phaseOf(r.due), random_.bits(n_, Draw::Key));
        arrivals_.advance();
        n_++;
        return r;
    }

private:
    const ClassPlan* plan_;
    RandomStream random_;
    Arrivals arrivals_;
    uint64_t instance_;
    uint64_t n_ = 0;
};

} // namespace loadgen
