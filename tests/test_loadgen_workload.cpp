// Checks of what kosh-loadgen sends and when: arrivals, rates that change, Zipf
// keys, and traffic split over several servers. Every random test uses a fixed
// seed, so it gives the same answer on every run.

#include "../bench/LoadgenWorkload.h"

#include <algorithm>
#include <cmath>
#include <iostream>
#include <string>
#include <vector>

using namespace loadgen;

namespace {

const uint64_t kSec = 1000000000;
int failures = 0;

void check(bool ok, const std::string& what) {
    if(!ok) {
        std::cout << "FAILED: " << what << "\n";
        failures++;
    }
}

bool near(double value, double expected, double tolerance) {
    return std::fabs(value - expected) <= tolerance * std::fabs(expected);
}

// Constant mode must stay what it was before connections had streams of their
// own: request n belongs to connection n % C and is due at intendedNs(n).
void testConstantMatchesTheFormula() {
    struct Case { uint64_t connections, threads, rate, warmup, duration; };
    for(const Case& k : {Case{8, 1, 1000, 1, 3}, Case{64, 4, 7919, 2, 2}, Case{7, 3, 333, 0, 5},
                         Case{5, 5, 3, 1, 4}, Case{100, 6, 50, 1, 1}}) {
        ClassConfig config;
        config.rate = k.rate;
        config.connections = k.connections;
        const ClassPlan plan(config, 0, 1, 1, k.warmup * kSec);
        const MeasuredSpan span{k.warmup * kSec, (k.warmup + k.duration) * kSec};
        uint64_t seen = 0, measured = 0;
        bool same = true;
        for(uint64_t t = 0; t < k.threads; t++) {
            std::vector<uint64_t> places;
            std::vector<Arrivals> arrivals;
            for(uint64_t i = t; i < k.connections; i += k.threads) {
                places.push_back(i);
                arrivals.push_back(plan.arrivalsOf(i));
            }
            Schedule schedule(arrivals, span.to);
            for(uint64_t turn = 0; !schedule.done(); turn++) {
                const uint64_t n = turn / places.size() * k.connections + places[turn % places.size()];
                const uint64_t due = schedule.nextDue();
                const size_t taken = schedule.take();
                same = same && due == intendedNs(n, k.rate) && taken == turn % places.size();
                measured += span.contains(due) ? 1 : 0;
                seen++;
            }
        }
        const std::string name = std::to_string(k.connections) + " connections at " + std::to_string(k.rate) + "/s";
        check(same, "same requests, same due times: " + name);
        check(seen == k.rate * (k.warmup + k.duration), "every request, once: " + name);
        check(measured == k.rate * k.duration, "measured by due time: " + name);
    }
}

void testRateProfile() {
    // 100/s, nothing from 2 s to 5 s, then 1000/s
    const RateProfile profile({{0, 100.0}, {2 * kSec, 0.0}, {5 * kSec, 1000.0}});
    size_t at = 0;
    check(profile.timeOf(0.0, at) == 0, "starts at zero");
    check(profile.timeOf(150.0, at) == 1500000000, "150 arrivals take 1.5 s at 100/s");
    check(profile.timeOf(200.0, at) == 5 * kSec, "the pause is skipped");
    check(profile.timeOf(700.0, at) == 5500000000, "500 more take 0.5 s at 1000/s");
    const RateProfile ends({{0, 100.0}, {kSec, 0.0}});
    at = 0;
    check(ends.timeOf(100.0, at) == UINT64_MAX, "a rate of zero for good means no more arrivals");
}

void testPoissonGaps() {
    ClassConfig config;
    config.rate = 80000;
    config.connections = 8;
    config.poisson = true;
    const ClassPlan plan(config, 0, 42, 1, 0);

    // One connection: exponential gaps at an eighth of the rate
    Arrivals one = plan.arrivalsOf(3);
    const int n = 1000000;
    double sum = 0.0, squares = 0.0;
    uint64_t previous = 0;
    for(int i = 0; i < n; i++) {
        const auto gap = static_cast<double>(one.due() - previous);
        previous = one.due();
        sum += gap;
        squares += gap * gap;
        one.advance();
    }
    const double mean = sum / n;
    check(near(mean, 100000.0, 0.01), "mean gap within 1% of 1/lambda: " + std::to_string(mean));
    const double cv = std::sqrt(squares / n - mean * mean) / mean;
    check(near(cv, 1.0, 0.02), "coefficient of variation within 2% of 1: " + std::to_string(cv));

    // All together: counts per ms have the class's mean, and a variance equal to it.
    // Connections that shared their random numbers would fail here.
    std::vector<Arrivals> all;
    for(uint64_t i = 0; i < 8; i++) all.push_back(plan.arrivalsOf(i));
    Schedule schedule(all, 10 * kSec);
    std::vector<double> perMs(10000, 0.0);
    uint64_t last = 0;
    bool ordered = true;
    while(!schedule.done()) {
        const uint64_t due = schedule.nextDue();
        ordered = ordered && due >= last;
        last = due;
        perMs[due / 1000000] += 1.0;
        schedule.take();
    }
    double total = 0.0, spread = 0.0;
    for(double count : perMs) total += count;
    const double average = total / 10000;
    for(double count : perMs) spread += (count - average) * (count - average);
    check(ordered, "due times come in order");
    check(near(average, 80.0, 0.01), "the streams add up to the class's rate: " + std::to_string(average));
    check(near(spread / 9999 / average, 1.0, 0.06), "the sum is Poisson too: variance/mean " + std::to_string(spread / 9999 / average));
}

void testSteps() {
    for(const bool poisson : {false, true}) {
        ClassConfig config;
        config.rate = 20000;
        config.poisson = poisson;
        config.steps = {{2, 80000}, {3, 5000}};
        const ClassPlan plan(config, 0, 7, 1, kSec);       // 1 s of warm-up
        std::vector<Arrivals> all;
        for(uint64_t i = 0; i < config.connections; i++) all.push_back(plan.arrivalsOf(i));
        Schedule schedule(all, 6 * kSec);
        std::vector<double> perSecond(6, 0.0);
        while(!schedule.done()) {
            perSecond[schedule.nextDue() / kSec] += 1.0;
            schedule.take();
        }
        const std::vector<double> expected{20000, 20000, 20000, 80000, 5000, 5000};
        for(size_t s = 0; s < 6; s++) {
            check(near(perSecond[s], expected[s], poisson ? 0.05 : 0.0001),
                  std::string(poisson ? "poisson" : "constant") + " rate in second " + std::to_string(s) + ": " +
                  std::to_string(perSecond[s]));
        }
    }
}

ClassConfig zipfClass(double s, uint64_t keys) {
    ClassConfig config;
    config.rate = 100000;
    config.keys = keys;
    config.poisson = true;
    config.zipf = true;
    config.zipfS = s;
    return config;
}

// Chi-square of the 50 most likely keys and the rest together: 50 degrees of
// freedom, 86.7 is passed by chance once in 1000
double chiSquare(const KeyChooser& chooser, const std::vector<uint64_t>& counts, uint64_t n) {
    std::vector<std::pair<double, uint64_t>> likely;
    chooser.forEachKey(0, [&](uint64_t key, double p) { likely.emplace_back(p, key); });
    std::sort(likely.rbegin(), likely.rend());
    double sum = 0.0, restP = 1.0;
    auto rest = static_cast<double>(n);
    for(size_t i = 0; i < 50; i++) {
        const double expected = likely[i].first * static_cast<double>(n);
        const auto got = static_cast<double>(counts[likely[i].second]);
        sum += (got - expected) * (got - expected) / expected;
        restP -= likely[i].first;
        rest -= got;
    }
    const double expected = restP * static_cast<double>(n);
    return sum + (rest - expected) * (rest - expected) / expected;
}

void testZipf() {
    const uint64_t n = 1000000;
    for(const double s : {0.0, 0.99, 1.2}) {
        const ClassPlan plan(zipfClass(s, 1000), 0, 3, 1, 0);
        std::vector<uint64_t> counts(1000, 0);
        RequestStream stream(plan, 0);
        for(uint64_t i = 0; i < n; i++) counts[stream.next().key]++;
        const double chi = chiSquare(plan.keys(), counts, n);
        check(chi < 86.7, "zipf " + std::to_string(s) + " fits, chi-square " + std::to_string(chi));

        // The probabilities themselves, against the definition
        double harmonic = 0.0, total = 0.0;
        for(int r = 1; r <= 1000; r++) harmonic += std::pow(r, -s);
        std::vector<double> p;
        plan.keys().forEachKey(0, [&](uint64_t, double probability) { p.push_back(probability); total += probability; });
        std::sort(p.rbegin(), p.rend());
        check(near(p[0], 1.0 / harmonic, 1e-9) && near(p[9], std::pow(10, -s) / harmonic, 1e-9), "rank 1 and rank 10 have 1/r^s");
        check(near(total, 1.0, 1e-9), "the probabilities add up to 1");
    }

    // Ranks are shuffled: the hottest keys aren't 0, 1, 2, 3
    const ClassPlan plan(zipfClass(0.99, 1000), 0, 3, 1, 0);
    std::vector<uint64_t> hottest;
    plan.keys().forEachKey(0, [&](uint64_t key, double) { if(hottest.size() < 4) hottest.push_back(key); });
    check(hottest != std::vector<uint64_t>({0, 1, 2, 3}), "the hottest keys aren't neighbours");
}

void testUniformKeys() {
    ClassConfig config;
    config.rate = 1000;
    config.keys = 1003;                 // not a multiple of 4: the last 3 stay unused
    config.connections = 4;
    const ClassPlan plan(config, 0, 9, 4, 0);
    std::vector<uint64_t> counts(1003, 0);
    bool own = true;
    for(uint64_t c = 0; c < 4; c++) {
        RequestStream stream(plan, c);
        for(int i = 0; i < 100000; i++) {
            const uint64_t key = stream.next().key;
            own = own && key % 4 == c;
            counts[key]++;
        }
    }
    check(own, "each connection asks only for its server's keys");
    uint64_t least = UINT64_MAX, most = 0;
    for(size_t key = 0; key < 1000; key++) {
        least = std::min(least, counts[key]);
        most = std::max(most, counts[key]);
    }
    check(least > 300 && most < 500, "about 400 each: " + std::to_string(least) + " to " + std::to_string(most));
}

// Four servers, one hot key: its server must get its traffic, and no more
void testSkewReachesTheRightServer() {
    ClassConfig config = zipfClass(1.2, 1000);
    config.connections = 10;            // 3, 3, 2 and 2 per server
    config.shiftAt = 5;
    config.shiftBy = 1;
    const ClassPlan plan(config, 0, 3, 4, 0);
    double before = 0.0, after = 0.0;
    for(uint64_t i = 0; i < 4; i++) {
        before += plan.keys().shareOf(i, 0);
        after += plan.keys().shareOf(i, 1);
    }
    check(near(before, 1.0, 1e-9) && near(after, 1.0, 1e-9), "the servers' shares add up to 1");

    std::vector<std::vector<double>> sent(2, std::vector<double>(4, 0.0));
    std::vector<std::vector<uint64_t>> keys(2, std::vector<uint64_t>(1000, 0));
    std::vector<double> perPhase(2, 0.0);
    for(uint64_t c = 0; c < config.connections; c++) {
        RequestStream stream(plan, c);
        for(Request r = stream.next(); r.due < 10 * kSec; r = stream.next()) {
            const size_t phase = r.due >= 5 * kSec ? 1 : 0;
            sent[phase][r.key % 4] += 1.0;
            keys[phase][r.key]++;
            perPhase[phase] += 1.0;
        }
    }
    for(size_t phase = 0; phase < 2; phase++) {
        check(near(perPhase[phase], 500000, 0.01), "the total rate stays the same: " + std::to_string(perPhase[phase]));
        for(uint64_t i = 0; i < 4; i++) {
            const double share = sent[phase][i] / perPhase[phase], expected = plan.keys().shareOf(i, phase);
            check(std::fabs(share - expected) < 0.01, "phase " + std::to_string(phase) + ", server " + std::to_string(i) +
                  ": " + std::to_string(share) + " of the traffic, expected " + std::to_string(expected));
        }
    }
    const auto hottest = [&](size_t phase) {
        return static_cast<size_t>(std::max_element(keys[phase].begin(), keys[phase].end()) - keys[phase].begin());
    };
    check(hottest(0) != hottest(1), "another key is hottest after the shift");
}

// Every thread has to carry its part of the traffic, however uneven the servers are
void testThreadsShareEveryServer() {
    struct Case { uint64_t connections, threads, instances; };
    for(const Case& k : {Case{64, 6, 2}, Case{64, 4, 2}, Case{64, 6, 1}, Case{60, 6, 3}, Case{10, 4, 4}, Case{7, 7, 2}, Case{64, 3, 2}}) {
        const auto dealt = dealConnections(k.connections, k.threads, k.instances);
        const std::string what = std::to_string(k.connections) + " connections, " + std::to_string(k.threads) +
                                 " threads, " + std::to_string(k.instances) + " servers";
        std::vector<int> seen(k.connections, 0);
        bool even = dealt.size() == k.threads, plain = true;
        for(uint64_t t = 0; t < dealt.size(); t++) {
            std::vector<uint64_t> of(k.instances, 0);
            for(size_t n = 0; n < dealt[t].size(); n++) {
                const uint64_t i = dealt[t][n];
                seen[i]++;
                of[i % k.instances]++;
                plain = plain && i == t + n * k.threads;
            }
            // Within one of the average, over all and from each server
            even = even && dealt[t].size() >= k.connections / k.threads && dealt[t].size() <= (k.connections + k.threads - 1) / k.threads;
            for(uint64_t s = 0; s < k.instances; s++) {
                const uint64_t mine = (k.connections + k.instances - 1 - s) / k.instances;
                even = even && of[s] >= mine / k.threads && of[s] <= (mine + k.threads - 1) / k.threads;
            }
        }
        check(even, "every thread has an even part of every server: " + what);
        check(std::all_of(seen.begin(), seen.end(), [](int n) { return n == 1; }), "each connection has one thread: " + what);
        if(k.instances == 1) check(plain, "one server's connections are dealt as before");
    }

    // The run that showed it: Zipf 1.5 puts 68% of the requests on one of two servers
    const double share[] = {0.679, 0.321};
    double busiest = 0.0;
    for(const auto& connections : dealConnections(64, 6, 2)) {
        double load = 0.0;
        for(uint64_t i : connections) load += share[i % 2] / 32;
        busiest = std::max(busiest, load);
    }
    check(busiest < 1.1 / 6, "no thread carries much more than a sixth: " + std::to_string(busiest));
}

void testStreamsRepeat() {
    const ClassPlan plan(zipfClass(0.99, 1000), 0, 5, 1, 0), again(zipfClass(0.99, 1000), 0, 5, 1, 0);
    const ClassPlan otherSeed(zipfClass(0.99, 1000), 0, 6, 1, 0), otherClass(zipfClass(0.99, 1000), 1, 5, 1, 0);

    // Walked in turns or one after the other, a connection's requests are the same
    std::vector<RequestStream> inTurns;
    for(uint64_t c = 0; c < 4; c++) inTurns.emplace_back(plan, c);
    std::vector<std::vector<Request>> seen(4);
    for(int i = 0; i < 1000; i++) for(size_t c = 0; c < 4; c++) seen[c].push_back(inTurns[c].next());

    const auto matching = [&](const ClassPlan& p, uint64_t connection, uint64_t as) {
        RequestStream stream(p, connection);
        int same = 0;
        for(const Request& r : seen[as]) {
            const Request got = stream.next();
            if(got.due == r.due && got.key == r.key && got.isSet == r.isSet) same++;
        }
        return same;
    };
    for(uint64_t c = 0; c < 4; c++) check(matching(again, c, c) == 1000, "the same seed gives the same requests");
    check(matching(otherSeed, 0, 0) == 0, "another seed gives others");
    check(matching(otherClass, 0, 0) == 0, "and so does another class");
    check(matching(plan, 1, 0) == 0, "and another connection");

    // The schedule and the requests walk the same due times
    Arrivals arrivals = plan.arrivalsOf(2);
    bool same = true;
    for(const Request& r : seen[2]) {
        same = same && arrivals.due() == r.due;
        arrivals.advance();
    }
    check(same, "a request is sent for the slot that came due");
}

void testSetRatio() {
    for(const double ratio : {0.0, 0.1, 1.0}) {
        ClassConfig config;
        config.rate = 1000;
        config.setRatio = ratio;
        const ClassPlan plan(config, 0, 1, 1, 0);
        RequestStream stream(plan, 0);
        double sets = 0.0;
        for(int i = 0; i < 100000; i++) sets += stream.next().isSet ? 1.0 : 0.0;
        check(std::fabs(sets / 100000 - ratio) < (ratio == 0.1 ? 0.005 : 1e-9), "SET ratio " + std::to_string(ratio));
    }
}

} // namespace

int main() {
    testConstantMatchesTheFormula();
    testRateProfile();
    testPoissonGaps();
    testSteps();
    testZipf();
    testUniformKeys();
    testSkewReachesTheRightServer();
    testThreadsShareEveryServer();
    testStreamsRepeat();
    testSetRatio();
    std::cout << (failures == 0 ? "ALL PASSED\n" : "SOME FAILED\n");
    return failures == 0 ? 0 : 1;
}
