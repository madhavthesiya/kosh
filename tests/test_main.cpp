#include <iostream>
#include <cassert>
#include <thread>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <functional>
#include <map>
#include <set>
#include <random>
#include <algorithm>
#include <memory>
#include <unordered_map>
#include <unordered_set>
#ifndef _WIN32
#include <csignal>
#include <sys/resource.h>
#include <sys/socket.h>
#include <unistd.h>
#endif
#include "../src/Poller.h"
#include "../src/KeyTable.h"
#include "../src/SipHash.h"
#include "../src/InMemoryStorage.h"
#include "../src/RedisLite.h"
#include "../src/RespParser.h"
#include "../src/Commands.h"
#include "../src/Integer.h"
#include "../src/Glob.h"
#include "../src/Version.h"

int passed = 0;
int failed = 0;

#define TEST(name) void name()
#define RUN_TEST(name) \
    std::cout << "  Running " << #name << "..."; \
    try { name(); passed++; std::cout << " PASSED" << std::endl; } \
    catch(const std::exception& e) { failed++; std::cout << " FAILED: " << e.what() << std::endl; }

#define ASSERT_TRUE(expr) if(!(expr)) throw std::runtime_error("Assertion failed: " #expr)
#define ASSERT_FALSE(expr) if(expr) throw std::runtime_error("Assertion failed: NOT " #expr)
#define ASSERT_EQ(a, b) if((a) != (b)) throw std::runtime_error("Assertion failed: " #a " != " #b)

// ==================== Basic Operations ====================

TEST(test_set_and_get) {
    InMemoryStorage s(10);
    s.set("name", "madhav");
    Result r = s.get("name");
    ASSERT_TRUE(r.success);
    ASSERT_EQ(r.value, "madhav");
}

TEST(test_get_nonexistent_key) {
    InMemoryStorage s(10);
    Result r = s.get("missing");
    ASSERT_FALSE(r.success);
    ASSERT_EQ(r.error, ErrorCode::KEY_NOT_FOUND);
}

TEST(test_overwrite_existing_key) {
    InMemoryStorage s(10);
    s.set("key", "v1");
    s.set("key", "v2");
    Result r = s.get("key");
    ASSERT_TRUE(r.success);
    ASSERT_EQ(r.value, "v2");
}

TEST(test_delete_key) {
    InMemoryStorage s(10);
    s.set("key", "val");
    Result r = s.del("key");
    ASSERT_TRUE(r.success);
    r = s.get("key");
    ASSERT_FALSE(r.success);
}

TEST(test_delete_nonexistent_key) {
    InMemoryStorage s(10);
    Result r = s.del("ghost");
    ASSERT_FALSE(r.success);
    ASSERT_EQ(r.error, ErrorCode::KEY_NOT_FOUND);
}

TEST(test_exists_found) {
    InMemoryStorage s(10);
    s.set("key", "val");
    Result r = s.exists("key");
    ASSERT_TRUE(r.success);
}

TEST(test_exists_not_found) {
    InMemoryStorage s(10);
    Result r = s.exists("nope");
    ASSERT_FALSE(r.success);
}

// ==================== LRU Eviction ====================

TEST(test_lru_eviction_basic) {
    InMemoryStorage s(2);
    s.set("A", "1");
    s.set("B", "2");
    s.set("C", "3");

    Result r = s.get("A");
    ASSERT_FALSE(r.success);
    r = s.get("B");
    ASSERT_TRUE(r.success);
    r = s.get("C");
    ASSERT_TRUE(r.success);
}

TEST(test_lru_refresh_with_get) {
    InMemoryStorage s(2);
    s.set("A", "1");
    s.set("B", "2");
    s.get("A");
    s.set("C", "3");

    Result r = s.get("A");
    ASSERT_TRUE(r.success);
    r = s.get("B");
    ASSERT_FALSE(r.success);
}

TEST(test_exists_does_not_refresh_lru) {
    InMemoryStorage s(2);
    s.set("A", "1");
    s.set("B", "2");
    s.exists("A");
    s.set("C", "3");

    Result r = s.get("A");
    ASSERT_FALSE(r.success);
}

TEST(test_lru_capacity_one) {
    InMemoryStorage s(1);
    s.set("A", "1");
    s.set("B", "2");

    Result r = s.get("A");
    ASSERT_FALSE(r.success);
    r = s.get("B");
    ASSERT_TRUE(r.success);
    ASSERT_EQ(r.value, "2");
}

TEST(test_capacity_zero_is_rejected) {
    // With room for no keys, the first SET used to evict from an empty LRU list:
    // back() of an empty std::list, which is undefined behaviour
    bool threw = false;
    try {
        InMemoryStorage s(0);
    } catch(const std::invalid_argument&) {
        threw = true;
    }
    ASSERT_TRUE(threw);
}

TEST(test_table_grows_with_the_keys) {
    // Nothing is allocated up front: the key table starts empty and grows a
    // bucket at a time as keys arrive (KeyTable). std::unordered_map grew all
    // at once, so it had to be presized to avoid a 20 ms stall at 85,000 keys.
    InMemoryStorage s(5000);
    ASSERT_EQ(s.bucketCount(), size_t{0});
    for(int i = 0; i < 5000; i++) s.set("key:" + std::to_string(i), "v");
    ASSERT_TRUE(s.bucketCount() > 0);
    for(int i = 0; i < 5000; i++) ASSERT_EQ(s.get("key:" + std::to_string(i)).value, "v");
}

TEST(test_huge_capacity_allocates_nothing_up_front) {
    // A capacity meant as "unlimited" must not allocate a table for it
    InMemoryStorage s(SIZE_MAX);
    ASSERT_EQ(s.bucketCount(), size_t{0});
    s.set("k", "v");
    ASSERT_TRUE(s.bucketCount() < 64);
    ASSERT_EQ(s.get("k").value, "v");
}

// ==================== Key Table ====================

struct TableEntry {
    std::string key;
};
struct TableKeyOf {
    static std::string_view key(const TableEntry& e) { return e.key; }
};
// Every key hashes alike: one bucket, a chain of children, and tags that
// always match, so every lookup has to compare keys
struct SameHash {
    size_t operator()(std::string_view) const { return 42; }
};

TEST(test_keytable_basics) {
    KeyTable<TableEntry, TableKeyOf> t;
    ASSERT_TRUE(t.find("a") == nullptr);
    TableEntry a{"a"}, b{"b"};
    ASSERT_FALSE(t.erase(&a));                  // an empty table: nothing to erase
    t.insert(&a);
    t.insert(&b);
    ASSERT_EQ(t.size(), size_t{2});
    ASSERT_TRUE(t.find("a") == &a);
    ASSERT_TRUE(t.find("b") == &b);
    ASSERT_TRUE(t.find("c") == nullptr);
    ASSERT_TRUE(t.erase(&a));
    ASSERT_FALSE(t.erase(&a));
    ASSERT_TRUE(t.find("a") == nullptr);
    ASSERT_EQ(t.size(), size_t{1});
}

TEST(test_keytable_one_long_chain) {
    KeyTable<TableEntry, TableKeyOf, SameHash> t;
    std::vector<TableEntry> entries(100);
    for(int i = 0; i < 100; i++) {
        entries[i].key = "k" + std::to_string(i);
        t.insert(&entries[i]);
    }
    ASSERT_TRUE(t.childBuckets() > 0);
    for(int i = 0; i < 100; i++) ASSERT_TRUE(t.find(entries[i].key) == &entries[i]);
    ASSERT_TRUE(t.find("missing") == nullptr);
    // Every other key: empties child buckets in the middle of the chain
    for(int i = 0; i < 100; i += 2) ASSERT_TRUE(t.erase(&entries[i]));
    for(int i = 0; i < 100; i++) ASSERT_EQ(t.find(entries[i].key) == &entries[i], i % 2 == 1);
    for(int i = 1; i < 100; i += 2) ASSERT_TRUE(t.erase(&entries[i]));
    ASSERT_EQ(t.size(), size_t{0});
    ASSERT_EQ(t.childBuckets(), size_t{0});     // every emptied child bucket was freed
}

TEST(test_keytable_matches_unordered_map) {
    // Random inserts, erases and lookups over 50,000 keys, through many
    // rehashes, checked against std::unordered_map after every operation.
    // forEach must visit every entry exactly once, mid-rehash included.
    KeyTable<TableEntry, TableKeyOf> t;
    std::unordered_map<std::string, TableEntry*> ref;
    std::vector<std::unique_ptr<TableEntry>> pool;     // owns the entries
    std::mt19937 rng(7);
    int checked_mid_rehash = 0;
    for(int op = 0; op < 200000; op++) {
        std::string k = "key:" + std::to_string(rng() % 50000);
        unsigned dice = rng() % 100;
        auto it = ref.find(k);
        if(dice < 50) {
            if(it == ref.end()) {
                pool.push_back(std::make_unique<TableEntry>(TableEntry{k}));
                t.insert(pool.back().get());
                ref[k] = pool.back().get();
            }
        } else if(dice < 75) {
            if(it != ref.end()) {
                ASSERT_TRUE(t.erase(it->second));
                ref.erase(it);
            }
        } else {
            ASSERT_TRUE(t.find(k) == (it == ref.end() ? nullptr : it->second));
        }
        ASSERT_EQ(t.size(), ref.size());
        if(op % 5000 == 0 || (t.rehashing() && checked_mid_rehash < 20)) {
            if(t.rehashing()) checked_mid_rehash++;
            std::unordered_set<const TableEntry*> seen;
            bool all_known = true;
            t.forEach([&](TableEntry& e) {
                auto r = ref.find(e.key);
                all_known = all_known && r != ref.end() && r->second == &e;
                ASSERT_TRUE(seen.insert(&e).second);        // never twice
            });
            ASSERT_TRUE(all_known);
            ASSERT_EQ(seen.size(), ref.size());
        }
    }
    ASSERT_TRUE(checked_mid_rehash > 0);
    for(const auto& [k, e] : ref) ASSERT_TRUE(t.find(k) == e);
}

TEST(test_keytable_rehash_is_incremental) {
    // Once a rehash starts, each insert moves at most one bucket chain (or
    // passes up to 10 empty buckets), so the rehash ends within as many
    // inserts as the old table had buckets: no insert moves them all.
    KeyTable<TableEntry, TableKeyOf> t;
    std::vector<std::unique_ptr<TableEntry>> pool;
    int n = 0;
    auto add = [&] {
        pool.push_back(std::make_unique<TableEntry>(TableEntry{"k" + std::to_string(n++)}));
        t.insert(pool.back().get());
    };
    for(int growths = 0; growths < 5; growths++) {
        while(!t.rehashing()) add();
        size_t old_buckets = t.bucketCount() / 3;    // the old table, and the new one twice its size
        size_t inserts = 0;
        while(t.rehashing()) {
            add();
            inserts++;
            ASSERT_TRUE(inserts <= old_buckets);
        }
    }
    for(const auto& e : pool) ASSERT_TRUE(t.find(e->key) == e.get());
}

TEST(test_keytable_scan) {
    // SCAN's guarantee, as Redis's: a key present for the whole scan comes
    // back at least once, however the table grows between steps. A table that
    // doesn't change gives every key exactly once, even caught mid-rehash.
    auto fullScan = [](const KeyTable<TableEntry, TableKeyOf>& t, std::map<std::string, int>& seen,
                       const std::function<void()>& between) {
        size_t cursor = 0;
        int steps = 0;
        do {
            cursor = t.scan(cursor, [&](const TableEntry& e) { seen[e.key]++; });
            between();
            ASSERT_TRUE(++steps < 1'000'000);
        } while(cursor != 0);
    };
    for(int n : {0, 1, 27, 28, 29, 1000, 5000}) {
        KeyTable<TableEntry, TableKeyOf> t;
        std::vector<std::unique_ptr<TableEntry>> pool;
        for(int i = 0; i < n; i++) {
            pool.push_back(std::make_unique<TableEntry>(TableEntry{"k" + std::to_string(i)}));
            t.insert(pool.back().get());
        }
        for(bool midRehash : {false, true}) {
            if(midRehash) {             // add keys until a rehash is in progress
                int extra = 0;
                while(!t.rehashing()) {
                    pool.push_back(std::make_unique<TableEntry>(TableEntry{"x" + std::to_string(extra++)}));
                    t.insert(pool.back().get());
                }
            }
            std::map<std::string, int> seen;
            fullScan(t, seen, [] {});
            ASSERT_EQ(seen.size(), pool.size());
            for(const auto& [key, count] : seen) ASSERT_EQ(count, 1);
        }
    }
    // Growing during the scan: from 1,000 keys, each step adds some (several
    // doublings, rehashes in progress between steps) and erases some of the new
    for(int perStep : {1, 7, 50}) {
        KeyTable<TableEntry, TableKeyOf> t;
        std::vector<std::unique_ptr<TableEntry>> original, added;
        for(int i = 0; i < 1000; i++) {
            original.push_back(std::make_unique<TableEntry>(TableEntry{"k" + std::to_string(i)}));
            t.insert(original.back().get());
        }
        std::map<std::string, int> seen;

        int next = 0, stepsMidRehash = 0;
        fullScan(t, seen, [&] {
            for(int j = 0; j < perStep; j++) {
                added.push_back(std::make_unique<TableEntry>(TableEntry{"n" + std::to_string(next++)}));
                t.insert(added.back().get());
            }
            if(added.size() % 3 == 0) t.erase(added[added.size() / 2].get());
            if(t.rehashing()) stepsMidRehash++;
        });
        ASSERT_TRUE(stepsMidRehash > 0);             // the scan crossed at least one rehash
        for(const auto& e : original) ASSERT_TRUE(seen.count(e->key) == 1);
    }
}

TEST(test_keytable_big_table_given_back) {
    // From 1 MB (16,384 buckets), tables are mapped from the OS, and a rehash
    // gives the moved part of the old one back as it goes. Halfway through
    // the rehash out of the 1 MB table, every entry must still be found, and
    // forEach must visit each one once.
    KeyTable<TableEntry, TableKeyOf> t;
    std::vector<std::unique_ptr<TableEntry>> pool;
    size_t since_start = 0;
    bool checked = false;
    for(int i = 0; i < 160000 && !checked; i++) {
        pool.push_back(std::make_unique<TableEntry>(TableEntry{"key:" + std::to_string(i)}));
        t.insert(pool.back().get());
        if(!(t.rehashing() && t.bucketCount() == 3 * 16384)) continue;
        if(++since_start < 8192) continue;
        for(const auto& e : pool) ASSERT_TRUE(t.find(e->key) == e.get());
        std::unordered_set<const TableEntry*> seen;
        t.forEach([&](TableEntry& e) { ASSERT_TRUE(seen.insert(&e).second); });
        ASSERT_EQ(seen.size(), pool.size());
        checked = true;
    }
    ASSERT_TRUE(checked);
}

// ==================== SipHash ====================

TEST(test_siphash24_reference_vectors) {
    // The 64 test vectors of the reference implementation (github.com/veorq/
    // SipHash, vectors.h): key 00 01 .. 0f, message i = bytes 00 01 .. i-1
    static const uint64_t expected[64] = {
        0x726fdb47dd0e0e31ull, 0x74f839c593dc67fdull, 0x0d6c8009d9a94f5aull,
        0x85676696d7fb7e2dull, 0xcf2794e0277187b7ull, 0x18765564cd99a68dull,
        0xcbc9466e58fee3ceull, 0xab0200f58b01d137ull, 0x93f5f5799a932462ull,
        0x9e0082df0ba9e4b0ull, 0x7a5dbbc594ddb9f3ull, 0xf4b32f46226bada7ull,
        0x751e8fbc860ee5fbull, 0x14ea5627c0843d90ull, 0xf723ca908e7af2eeull,
        0xa129ca6149be45e5ull, 0x3f2acc7f57c29bdbull, 0x699ae9f52cbe4794ull,
        0x4bc1b3f0968dd39cull, 0xbb6dc91da77961bdull, 0xbed65cf21aa2ee98ull,
        0xd0f2cbb02e3b67c7ull, 0x93536795e3a33e88ull, 0xa80c038ccd5ccec8ull,
        0xb8ad50c6f649af94ull, 0xbce192de8a85b8eaull, 0x17d835b85bbb15f3ull,
        0x2f2e6163076bcfadull, 0xde4daaaca71dc9a5ull, 0xa6a2506687956571ull,
        0xad87a3535c49ef28ull, 0x32d892fad841c342ull, 0x7127512f72f27cceull,
        0xa7f32346f95978e3ull, 0x12e0b01abb051238ull, 0x15e034d40fa197aeull,
        0x314dffbe0815a3b4ull, 0x027990f029623981ull, 0xcadcd4e59ef40c4dull,
        0x9abfd8766a33735cull, 0x0e3ea96b5304a7d0ull, 0xad0c42d6fc585992ull,
        0x187306c89bc215a9ull, 0xd4a60abcf3792b95ull, 0xf935451de4f21df2ull,
        0xa9538f0419755787ull, 0xdb9acddff56ca510ull, 0xd06c98cd5c0975ebull,
        0xe612a3cb9ecba951ull, 0xc766e62cfcadaf96ull, 0xee64435a9752fe72ull,
        0xa192d576b245165aull, 0x0a8787bf8ecb74b2ull, 0x81b3e73d20b49b6full,
        0x7fa8220ba3b2eceaull, 0x245731c13ca42499ull, 0xb78dbfaf3a8d83bdull,
        0xea1ad565322a1a0bull, 0x60e61c23a3795013ull, 0x6606d7e446282b93ull,
        0x6ca4ecb15c5f91e1ull, 0x9f626da15c9625f3ull, 0xe51b38608ef25f57ull,
        0x958a324ceb064572ull,
    };
    const uint64_t k0 = 0x0706050403020100ull, k1 = 0x0f0e0d0c0b0a0908ull;
    unsigned char message[64];
    for(int i = 0; i < 64; i++) message[i] = static_cast<unsigned char>(i);
    for(int len = 0; len < 64; len++) {
        ASSERT_EQ((sipHash<2, 4>(k0, k1, message, static_cast<size_t>(len))), expected[len]);
    }
}

TEST(test_siphash13_matches_cpython) {
    // CPython hashes bytes with SipHash-1-3, and PYTHONHASHSEED=0 makes its key
    // all zeros: these are hash(b) & (2**64 - 1) from Python 3.12, an
    // implementation independent of this one. (Python hashes b"" to 0 without
    // SipHash, so it isn't compared. And python3 -I or -E would ignore
    // PYTHONHASHSEED and hash with a random key: values from such a run
    // differ every time.)
    unsigned char bytes[63];
    for(int i = 0; i < 63; i++) bytes[i] = static_cast<unsigned char>(i);
    const std::string hundred(100, 'x');
    struct Case { const void* data; size_t len; uint64_t expected; };
    const Case cases[] = {
        {"a", 1, 0x407448d2b89b1813ull},
        {"abc", 3, 0xc03bc3a0042630f2ull},
        {"key:000000000001", 16, 0x789c96b712070d0aull},
        {bytes, 7, 0x2f098ab0c751325aull},
        {bytes, 8, 0xead411e67ebe2eeaull},
        {bytes, 15, 0xf30eb725bb91c9eaull},
        {bytes, 63, 0x385d3e39e5f37359ull},
        {hundred.data(), 100, 0x12de6d6e12e5750cull},
    };
    for(const auto& c : cases) ASSERT_EQ((sipHash<1, 3>(0, 0, c.data, c.len)), c.expected);
}

TEST(test_keyed_hash_depends_on_the_key) {
    // Different keys scatter the same strings differently; the same key
    // always gives the same hash
    SipKey a = SipKey::random(), b = SipKey::random();
    ASSERT_TRUE(a.k0 != b.k0 || a.k1 != b.k1);   // 128 random bits each
    KeyedHash ha{a}, hb{b}, ha_again{a};
    int same = 0;
    for(int i = 0; i < 100; i++) {
        std::string key = "key:" + std::to_string(i);
        ASSERT_EQ(ha(key), ha_again(key));
        same += ha(key) == hb(key);
    }
    ASSERT_EQ(same, 0);

    // And a table works with it
    KeyTable<TableEntry, TableKeyOf, KeyedHash> t(ha);
    std::vector<TableEntry> entries(1000);
    for(int i = 0; i < 1000; i++) {
        entries[i].key = "k" + std::to_string(i);
        t.insert(&entries[i]);
    }
    for(int i = 0; i < 1000; i++) ASSERT_TRUE(t.find(entries[i].key) == &entries[i]);
}

TEST(test_tables_hash_with_their_own_key) {
    // A table hashes with the hasher it was given, not a default-constructed
    // one (which, for KeyedHash, would be the all-zero key every process shares)
    SipKey key = SipKey::random();
    KeyTable<TableEntry, TableKeyOf, KeyedHash> t{KeyedHash{key}};
    ASSERT_EQ(t.hashOf("some key"), KeyedHash{key}("some key"));
    ASSERT_TRUE(t.hashOf("some key") != KeyedHash{}("some key"));

    // Every storage draws its own random key, so no one can precompute a
    // collision that works on all of them
    InMemoryStorage a(10), b(10);
    int same = 0;
    for(int i = 0; i < 100; i++) {
        std::string k = "key:" + std::to_string(i);
        ASSERT_EQ(a.hashOf(k), a.hashOf(k));
        same += a.hashOf(k) == b.hashOf(k);
        ASSERT_TRUE(a.hashOf(k) != KeyedHash{}(k));
        ASSERT_TRUE(a.hashOf(k) != std::hash<std::string_view>{}(k));
    }
    ASSERT_EQ(same, 0);
}

// ==================== SIEVE Eviction ====================

TEST(test_sieve_evicts_first_unvisited_key) {
    // A B C, then A is read; D needs room. The hand starts at the oldest (A),
    // finds it visited, clears the bit and moves on to B, which goes.
    InMemoryStorage s(3, nullptr, EvictionPolicy::SIEVE);
    s.set("A", "1");
    s.set("B", "2");
    s.set("C", "3");
    s.get("A");
    s.set("D", "4");
    ASSERT_TRUE(s.exists("A").success);
    ASSERT_FALSE(s.exists("B").success);
    ASSERT_TRUE(s.exists("C").success);
    ASSERT_TRUE(s.exists("D").success);
}

TEST(test_sieve_differs_from_lru) {
    // Both keys read, B then A. LRU evicts B, the less recently used. SIEVE's
    // hand clears A (the oldest), then B, wraps round and evicts A: a hit
    // never moves a key, so the oldest goes although it was read last.
    for(EvictionPolicy policy : {EvictionPolicy::LRU, EvictionPolicy::SIEVE}) {
        InMemoryStorage s(2, nullptr, policy);
        s.set("A", "1");
        s.set("B", "2");
        s.get("B");
        s.get("A");
        s.set("C", "3");
        bool sieve = policy == EvictionPolicy::SIEVE;
        ASSERT_EQ(s.exists("A").success, !sieve);
        ASSERT_EQ(s.exists("B").success, sieve);
        ASSERT_TRUE(s.exists("C").success);
    }
}

TEST(test_sieve_hand_moves_off_a_deleted_key) {
    // A B C, a read of A, then D: the hand clears A, evicts B and stops on C.
    // Deleting C must move the hand on, to D: left on the erased node it
    // would dangle (ASan reports that), and sent back to the oldest it would
    // evict A next instead of D.
    InMemoryStorage s(3, nullptr, EvictionPolicy::SIEVE);
    s.set("A", "1");
    s.set("B", "2");
    s.set("C", "3");
    s.get("A");
    s.set("D", "4");            // evicts B; the hand is on C
    ASSERT_FALSE(s.exists("B").success);
    s.del("C");                 // the hand moves to D
    s.set("E", "5");            // there's room: A, D, E
    s.set("F", "6");            // full: the hand is on D, unvisited, so D goes
    ASSERT_FALSE(s.exists("D").success);
    ASSERT_TRUE(s.exists("A").success);
    ASSERT_TRUE(s.exists("E").success);
    ASSERT_TRUE(s.exists("F").success);
}

// Which keys a cache holds under each policy, written differently from the
// engine on purpose: a vector with the oldest key first and SIEVE's hand as
// an index, where the engine uses list iterators. Slow (every step is a
// linear search), and fine for a few dozen keys.
struct EvictionModel {
    EvictionPolicy policy;
    size_t capacity;
    std::vector<std::string> queue;         // oldest first, newest last
    std::map<std::string, bool> visited;    // the keys held, and their bits
    long hand = -1;                         // index into queue; -1: start from the oldest

    bool has(const std::string& k) const { return visited.count(k) > 0; }
    size_t indexOf(const std::string& k) const {
        return static_cast<size_t>(std::find(queue.begin(), queue.end(), k) - queue.begin());
    }
    void hit(const std::string& k) {
        if(policy == EvictionPolicy::SIEVE) {
            visited[k] = true;
        } else {                                // LRU: to the newest end
            queue.erase(queue.begin() + static_cast<std::ptrdiff_t>(indexOf(k)));
            queue.push_back(k);
        }
    }
    // Later entries shift down one. A hand on a later key follows it; a hand
    // on the removed key stays at i, which now holds the next newer key, or
    // nothing if the newest was removed.
    void remove(size_t i) {
        if(hand > static_cast<long>(i)) hand--;
        visited.erase(queue[i]);
        queue.erase(queue.begin() + static_cast<std::ptrdiff_t>(i));
        if(hand == static_cast<long>(queue.size())) hand = -1;
    }
    void evict() {
        size_t i = 0;                           // LRU: the oldest
        if(policy == EvictionPolicy::SIEVE) {
            i = hand >= 0 ? static_cast<size_t>(hand) : 0;
            while(visited[queue[i]]) {
                visited[queue[i]] = false;
                i = (i + 1) % queue.size();     // towards the newest, wrapping round
            }
            hand = static_cast<long>(i);
        }
        remove(i);
    }
    void set(const std::string& k) {
        if(has(k)) return hit(k);
        if(queue.size() >= capacity) evict();
        queue.push_back(k);
        visited[k] = false;
    }
    bool get(const std::string& k) {
        if(!has(k)) return false;
        hit(k);
        return true;
    }
    void del(const std::string& k) {
        if(has(k)) remove(indexOf(k));
    }
};

TEST(test_eviction_matches_a_model) {
    // Random GETs, SETs and DELs of 30 keys in room for 8, under each policy.
    // After every operation, every key must be present in the engine exactly
    // when it is in the model. EXISTS doesn't count as a use, so checking
    // doesn't change what is evicted.
    for(EvictionPolicy policy : {EvictionPolicy::LRU, EvictionPolicy::SIEVE}) {
        InMemoryStorage s(8, nullptr, policy);
        EvictionModel model{policy, 8, {}, {}, -1};
        std::mt19937 rng(policy == EvictionPolicy::SIEVE ? 2 : 1);
        for(int op = 0; op < 50000; op++) {
            std::string k = "k" + std::to_string(rng() % 30);
            unsigned dice = rng() % 100;
            if(dice < 45) {
                ASSERT_EQ(s.get(k).success, model.get(k));
            } else if(dice < 90) {
                s.set(k, "v");
                model.set(k);
            } else {
                s.del(k);
                model.del(k);
            }
            for(int j = 0; j < 30; j++) {
                std::string key = "k" + std::to_string(j);
                if(s.exists(key).success != model.has(key)) {
                    throw std::runtime_error(std::string(policy == EvictionPolicy::SIEVE ? "SIEVE" : "LRU") +
                                             ", operation " + std::to_string(op) + ": " + key +
                                             " is held by one of engine and model only");
                }
            }
        }
    }
}

TEST(test_load_file_with_a_key_twice) {
    // A key listed twice used to leave its first queue node behind with no
    // entry; evicting that node erased data_.end(), undefined behaviour.
    const std::string filename = "test_key_twice.dat";
    {
        std::ofstream out(filename);
        out << "S|a=1\nS|a=2\nS|b=3\n";
    }
    InMemoryStorage s(2);
    ASSERT_TRUE(s.loadFromFile(filename).success);
    ASSERT_EQ(s.get("a").value, "2");
    s.set("c", "4");            // evicts, through every node in the queue
    s.set("d", "5");
    s.set("e", "6");
    ASSERT_TRUE(s.exists("e").success);
    std::remove(filename.c_str());
}

// ==================== TTL Expiration ====================

TEST(test_ttl_expiration) {
    InMemoryStorage s(10);
    s.set("temp", "data", 1);
    
    Result r = s.get("temp");
    ASSERT_TRUE(r.success);

    std::this_thread::sleep_for(std::chrono::milliseconds(1100));

    r = s.get("temp");
    ASSERT_FALSE(r.success);
}

TEST(test_ttl_check_remaining) {
    InMemoryStorage s(10);
    s.set("key", "val", 10);

    Result r = s.ttl("key");
    ASSERT_TRUE(r.success);
    int remaining = std::stoi(r.value);
    ASSERT_TRUE(remaining >= 8 && remaining <= 10);
}

TEST(test_ttl_no_expiry) {
    InMemoryStorage s(10);
    s.set("key", "val");

    Result r = s.ttl("key");
    ASSERT_TRUE(r.success);
    ASSERT_EQ(r.value, "-1");
}

TEST(test_expire_existing_key) {
    InMemoryStorage s(10);
    s.set("key", "val");

    s.expire("key", 1);
    Result r = s.get("key");
    ASSERT_TRUE(r.success);

    std::this_thread::sleep_for(std::chrono::milliseconds(1100));

    r = s.get("key");
    ASSERT_FALSE(r.success);
}

TEST(test_exists_removes_expired_key) {
    InMemoryStorage s(10);
    s.set("key", "val", 1);

    std::this_thread::sleep_for(std::chrono::milliseconds(1100));

    Result r = s.exists("key");
    ASSERT_FALSE(r.success);
}

// ==================== TTL > LRU Priority ====================

TEST(test_ttl_evicted_before_lru) {
    InMemoryStorage s(2);
    s.set("A", "1", 1);
    s.set("B", "2");

    std::this_thread::sleep_for(std::chrono::milliseconds(1100));

    s.set("C", "3");

    Result r = s.get("A");
    ASSERT_FALSE(r.success);
    r = s.get("B");
    ASSERT_TRUE(r.success);
    ASSERT_EQ(r.value, "2");
    r = s.get("C");
    ASSERT_TRUE(r.success);
}

TEST(test_expired_keys_evicted_before_live_ones) {
    // Capacity 2. A expires, but was used after B, so B is at the least
    // recently used end. SET only looked for expired keys at that end, and
    // LPUSH, SADD and HSET didn't look at all: both evicted live B and kept
    // expired A.
    for(bool use_lpush : {false, true}) {
        InMemoryStorage s(2);
        s.set("B", "2");
        s.setExpiringAt("A", "1", InMemoryStorage::unixTimeMs() + 50);
        std::this_thread::sleep_for(std::chrono::milliseconds(100));
        if(use_lpush) s.lpush("C", {"x"});
        else s.set("C", "3");
        ASSERT_TRUE(s.exists("B").success);
        ASSERT_TRUE(s.exists("C").success);
        ASSERT_FALSE(s.exists("A").success);
    }
}

// ==================== Persistence ====================

TEST(test_save_and_load) {
    const std::string filename = "test_save_load.dat";
    {
        InMemoryStorage s(10);
        s.set("name", "madhav");
        s.set("lang", "cpp");
        s.saveToFile(filename);
    }
    {
        InMemoryStorage s(10);
        Result r = s.loadFromFile(filename);
        ASSERT_TRUE(r.success);

        r = s.get("name");
        ASSERT_TRUE(r.success);
        ASSERT_EQ(r.value, "madhav");

        r = s.get("lang");
        ASSERT_TRUE(r.success);
        ASSERT_EQ(r.value, "cpp");
    }
    std::remove(filename.c_str());
}

TEST(test_load_enforces_capacity) {
    const std::string filename = "test_capacity.dat";
    {
        InMemoryStorage s(10);
        s.set("A", "1");
        s.set("B", "2");
        s.set("C", "3");
        s.set("D", "4");
        s.set("E", "5");
        s.saveToFile(filename);
    }
    {
        InMemoryStorage s(2);
        s.loadFromFile(filename);

        int count = 0;
        if(s.get("A").success) count++;
        if(s.get("B").success) count++;
        if(s.get("C").success) count++;
        if(s.get("D").success) count++;
        if(s.get("E").success) count++;
        ASSERT_EQ(count, 2);
    }
    std::remove(filename.c_str());
}

TEST(test_save_skips_expired_keys) {
    const std::string filename = "test_expired.dat";
    {
        InMemoryStorage s(10);
        s.set("alive", "yes");
        s.set("dead", "no", 1);

        std::this_thread::sleep_for(std::chrono::milliseconds(1100));

        s.saveToFile(filename);
    }
    {
        InMemoryStorage s(10);
        s.loadFromFile(filename);

        Result r = s.get("alive");
        ASSERT_TRUE(r.success);
        ASSERT_EQ(r.value, "yes");

        r = s.get("dead");
        ASSERT_FALSE(r.success);
    }
    std::remove(filename.c_str());
}

TEST(test_load_nonexistent_file) {
    InMemoryStorage s(10);
    Result r = s.loadFromFile("does_not_exist.dat");
    ASSERT_FALSE(r.success);
    ASSERT_EQ(r.error, ErrorCode::FILE_ERROR);
}

// ==================== Controller Validation ====================

TEST(test_controller_empty_key) {
    InMemoryStorage s(10);
    RedisLite redis(s);

    Result r = redis.get("");
    ASSERT_FALSE(r.success);
    ASSERT_EQ(r.error, ErrorCode::INVALID_KEY);

    r = redis.set("", "val");
    ASSERT_FALSE(r.success);

    r = redis.del("");
    ASSERT_FALSE(r.success);

    r = redis.exists("");
    ASSERT_FALSE(r.success);
}

// ==================== List Operations ====================

TEST(test_lpush_and_lrange) {
    InMemoryStorage s(10);
    Result r = s.lpush("mylist", {"c", "b", "a"});
    ASSERT_TRUE(r.success);
    ASSERT_EQ(r.value, "3");  // length after push

    r = s.lrange("mylist", 0, -1);  // get all elements
    ASSERT_TRUE(r.success);
    ASSERT_EQ(r.values.size(), (size_t)3);
    // LPUSH pushes each in order, so last pushed is first: a, b, c
    ASSERT_EQ(r.values[0], "a");
    ASSERT_EQ(r.values[1], "b");
    ASSERT_EQ(r.values[2], "c");
}

TEST(test_rpush_and_lrange) {
    InMemoryStorage s(10);
    s.rpush("mylist", {"a", "b", "c"});

    Result r = s.lrange("mylist", 0, -1);
    ASSERT_TRUE(r.success);
    ASSERT_EQ(r.values.size(), (size_t)3);
    ASSERT_EQ(r.values[0], "a");
    ASSERT_EQ(r.values[1], "b");
    ASSERT_EQ(r.values[2], "c");
}

TEST(test_lpop_and_rpop) {
    InMemoryStorage s(10);
    s.rpush("mylist", {"a", "b", "c"});

    Result r = s.lpop("mylist");
    ASSERT_TRUE(r.success);
    ASSERT_EQ(r.value, "a");

    r = s.rpop("mylist");
    ASSERT_TRUE(r.success);
    ASSERT_EQ(r.value, "c");

    r = s.llen("mylist");
    ASSERT_EQ(r.value, "1");  // only "b" remains
}

TEST(test_lpop_empty_list_deletes_key) {
    InMemoryStorage s(10);
    s.rpush("mylist", {"only"});
    s.lpop("mylist");

    // Key should be auto-deleted when list becomes empty (Redis behavior)
    Result r = s.exists("mylist");
    ASSERT_FALSE(r.success);
}

TEST(test_lrange_negative_indices) {
    InMemoryStorage s(10);
    s.rpush("mylist", {"a", "b", "c", "d", "e"});

    // -2 means second-to-last, -1 means last
    Result r = s.lrange("mylist", -3, -1);
    ASSERT_TRUE(r.success);
    ASSERT_EQ(r.values.size(), (size_t)3);
    ASSERT_EQ(r.values[0], "c");
    ASSERT_EQ(r.values[1], "d");
    ASSERT_EQ(r.values[2], "e");
}

TEST(test_llen) {
    InMemoryStorage s(10);
    Result r = s.llen("empty");
    ASSERT_EQ(r.value, "0");

    s.rpush("mylist", {"a", "b"});
    r = s.llen("mylist");
    ASSERT_EQ(r.value, "2");
}

// ==================== Set Operations ====================

TEST(test_sadd_and_smembers) {
    InMemoryStorage s(10);
    Result r = s.sadd("myset", {"a", "b", "c"});
    ASSERT_TRUE(r.success);
    ASSERT_EQ(r.value, "3");  // all 3 added

    r = s.smembers("myset");
    ASSERT_TRUE(r.success);
    ASSERT_EQ(r.values.size(), (size_t)3);
}

TEST(test_sadd_duplicates) {
    InMemoryStorage s(10);
    s.sadd("myset", {"a", "b"});
    Result r = s.sadd("myset", {"b", "c"});  // "b" already exists
    ASSERT_EQ(r.value, "1");  // only "c" was newly added
}

TEST(test_srem) {
    InMemoryStorage s(10);
    s.sadd("myset", {"a", "b", "c"});
    Result r = s.srem("myset", {"b", "x"});  // "x" doesn't exist
    ASSERT_EQ(r.value, "1");  // only "b" was removed

    r = s.scard("myset");
    ASSERT_EQ(r.value, "2");
}

TEST(test_sismember) {
    InMemoryStorage s(10);
    s.sadd("myset", {"a", "b"});

    Result r = s.sismember("myset", "a");
    ASSERT_EQ(r.value, "1");  // exists

    r = s.sismember("myset", "z");
    ASSERT_EQ(r.value, "0");  // doesn't exist
}

TEST(test_srem_empty_set_deletes_key) {
    InMemoryStorage s(10);
    s.sadd("myset", {"only"});
    s.srem("myset", {"only"});

    Result r = s.exists("myset");
    ASSERT_FALSE(r.success);  // key auto-deleted
}

// ==================== Hash Operations ====================

TEST(test_hset_and_hget) {
    InMemoryStorage s(10);
    Result r = s.hset("user", {{"name", "madhav"}, {"age", "21"}});
    ASSERT_TRUE(r.success);
    ASSERT_EQ(r.value, "2");  // 2 new fields added

    r = s.hget("user", "name");
    ASSERT_TRUE(r.success);
    ASSERT_EQ(r.value, "madhav");

    r = s.hget("user", "age");
    ASSERT_TRUE(r.success);
    ASSERT_EQ(r.value, "21");
}

TEST(test_hset_overwrite_field) {
    InMemoryStorage s(10);
    s.hset("user", {{"name", "old"}});
    Result r = s.hset("user", {{"name", "new"}});
    ASSERT_EQ(r.value, "0");  // 0 new fields (overwritten existing)

    r = s.hget("user", "name");
    ASSERT_EQ(r.value, "new");
}

TEST(test_hdel) {
    InMemoryStorage s(10);
    s.hset("user", {{"name", "madhav"}, {"age", "21"}, {"lang", "cpp"}});
    Result r = s.hdel("user", {"age", "ghost"});
    ASSERT_EQ(r.value, "1");  // only "age" was deleted

    r = s.hlen("user");
    ASSERT_EQ(r.value, "2");
}

TEST(test_hgetall) {
    InMemoryStorage s(10);
    s.hset("user", {{"name", "madhav"}, {"lang", "cpp"}});

    Result r = s.hgetall("user");
    ASSERT_TRUE(r.success);
    ASSERT_EQ(r.values.size(), (size_t)4);  // 2 field-value pairs = 4 elements
}

TEST(test_hget_missing_field) {
    InMemoryStorage s(10);
    s.hset("user", {{"name", "madhav"}});

    Result r = s.hget("user", "phone");
    ASSERT_FALSE(r.success);
    ASSERT_EQ(r.error, ErrorCode::KEY_NOT_FOUND);
}

// ==================== Type Safety ====================

TEST(test_type_command) {
    InMemoryStorage s(10);
    s.set("str", "hello");
    s.lpush("lst", {"a"});
    s.sadd("st", {"x"});
    s.hset("hs", {{"k", "v"}});

    ASSERT_EQ(s.type("str").value, "string");
    ASSERT_EQ(s.type("lst").value, "list");
    ASSERT_EQ(s.type("st").value, "set");
    ASSERT_EQ(s.type("hs").value, "hash");
    ASSERT_EQ(s.type("nope").value, "none");
}

TEST(test_wrong_type_get_on_list) {
    InMemoryStorage s(10);
    s.lpush("mylist", {"a"});

    Result r = s.get("mylist");  // GET is a string op — can't use on list
    ASSERT_FALSE(r.success);
    ASSERT_EQ(r.error, ErrorCode::WRONG_TYPE);
}

TEST(test_wrong_type_lpush_on_string) {
    InMemoryStorage s(10);
    s.set("name", "madhav");

    Result r = s.lpush("name", {"oops"});  // LPUSH on a string key
    ASSERT_FALSE(r.success);
    ASSERT_EQ(r.error, ErrorCode::WRONG_TYPE);
}

TEST(test_set_overwrites_any_type) {
    InMemoryStorage s(10);
    s.lpush("key", {"a", "b"});

    // SET should overwrite regardless of existing type (Redis behavior)
    s.set("key", "string_now");
    Result r = s.get("key");
    ASSERT_TRUE(r.success);
    ASSERT_EQ(r.value, "string_now");
    ASSERT_EQ(s.type("key").value, "string");
}

// ==================== Eviction with Mixed Types ====================

TEST(test_lru_evicts_across_types) {
    InMemoryStorage s(2);
    s.set("str", "hello");
    s.sadd("myset", {"a"});
    // Cache is full (2 keys). Adding a 3rd should evict "str" (LRU)
    s.lpush("mylist", {"x"});

    Result r = s.get("str");
    ASSERT_FALSE(r.success);  // evicted

    r = s.scard("myset");
    ASSERT_EQ(r.value, "1");  // still alive

    r = s.llen("mylist");
    ASSERT_EQ(r.value, "1");  // still alive
}

TEST(test_reads_of_lists_sets_and_hashes_count_as_a_use) {
    // Room for two keys, "k" older than "other". A read of "k" must keep it, so
    // that "other" is evicted. Only GET and MGET used to count, so a hash read
    // all day was evicted as if nobody used it. TYPE, TTL and EXISTS don't
    // count (probed on Redis 7.0.15 with OBJECT IDLETIME).
    struct Case {
        const char* read;
        std::function<void(InMemoryStorage&)> create, use;
        bool counts;
    };
    auto list = [](InMemoryStorage& s) { s.rpush("k", {"a", "b"}); };
    auto set = [](InMemoryStorage& s) { s.sadd("k", {"a"}); };
    auto hash = [](InMemoryStorage& s) { s.hset("k", {{"f", "v"}}); };
    const std::vector<Case> cases = {
        {"LRANGE", list, [](InMemoryStorage& s) { s.lrange("k", 0, -1); }, true},
        {"LRANGE, empty range", list, [](InMemoryStorage& s) { s.lrange("k", 5, 9); }, true},
        {"LLEN", list, [](InMemoryStorage& s) { s.llen("k"); }, true},
        {"SMEMBERS", set, [](InMemoryStorage& s) { s.smembers("k"); }, true},
        {"SISMEMBER", set, [](InMemoryStorage& s) { s.sismember("k", "a"); }, true},
        {"SCARD", set, [](InMemoryStorage& s) { s.scard("k"); }, true},
        {"HGET", hash, [](InMemoryStorage& s) { s.hget("k", "f"); }, true},
        {"HGET, no such field", hash, [](InMemoryStorage& s) { s.hget("k", "none"); }, true},
        {"HGETALL", hash, [](InMemoryStorage& s) { s.hgetall("k"); }, true},
        {"HLEN", hash, [](InMemoryStorage& s) { s.hlen("k"); }, true},
        {"TYPE", hash, [](InMemoryStorage& s) { s.type("k"); }, false},
        {"TTL", hash, [](InMemoryStorage& s) { s.ttl("k"); }, false},
        {"EXISTS", hash, [](InMemoryStorage& s) { s.exists("k"); }, false},
    };
    for(EvictionPolicy policy : {EvictionPolicy::LRU, EvictionPolicy::SIEVE}) {
        for(const Case& c : cases) {
            InMemoryStorage s(2, nullptr, policy);
            c.create(s);
            s.set("other", "v");
            c.use(s);
            s.set("new", "v");
            if(s.exists("k").success != c.counts || s.exists("other").success == c.counts) {
                throw std::runtime_error(std::string(policy == EvictionPolicy::SIEVE ? "SIEVE" : "LRU") + ", " +
                                         c.read + (c.counts ? " didn't count as a use" : " counted as a use"));
            }
        }
    }
}

TEST(test_reads_remove_an_expired_list_set_or_hash) {
    // As GET does: the key goes, and its removal is counted as an expiry
    InMemoryStorage s(10);
    s.rpush("l", {"a"});
    s.sadd("s", {"a"});
    s.hset("h", {{"f", "v"}});
    for(const char* key : {"l", "s", "h"}) ASSERT_TRUE(s.expireAt(key, InMemoryStorage::unixTimeMs() + 20).success);
    std::this_thread::sleep_for(std::chrono::milliseconds(40));
    ASSERT_EQ(s.llen("l").value, "0");
    ASSERT_EQ(s.scard("s").value, "0");
    ASSERT_FALSE(s.hget("h", "f").success);
    ASSERT_EQ(s.stats().expired_keys, uint64_t(3));
}

// ==================== AOF Persistence ====================

// Helper: count RESP commands in raw AOF data
size_t countRespCommands(const std::string& raw) {
    std::string buf = raw;
    size_t count = 0;
    while(!buf.empty()) {
        auto parsed = RespParser::parse(buf);
        if(parsed.status != RespParser::ParseStatus::Ok) break;
        buf.erase(0, parsed.consumed);
        if(!parsed.args.empty()) count++;
    }
    return count;
}

TEST(test_aof_basic_replay) {
    const std::string aof_file = "test_aof_basic.aof";
    std::remove(aof_file.c_str());
    // Phase 1: Write with AOF logging
    {
        AOFLogger aof(aof_file);
        InMemoryStorage s(10, &aof);
        s.set("name", "madhav");
        s.set("lang", "cpp");
        s.del("lang");
    }
    // Phase 2: Create fresh storage, replay AOF — state should be restored
    {
        AOFLogger aof(aof_file);
        InMemoryStorage s(10, &aof);
        replayAOF(s, aof);

        Result r = s.get("name");
        ASSERT_TRUE(r.success);
        ASSERT_EQ(r.value, "madhav");

        r = s.get("lang");
        ASSERT_FALSE(r.success);  // was deleted
    }
    std::remove(aof_file.c_str());
}

TEST(test_aof_all_types) {
    const std::string aof_file = "test_aof_types.aof";
    std::remove(aof_file.c_str());
    {
        AOFLogger aof(aof_file);
        InMemoryStorage s(10, &aof);
        s.set("str", "hello");
        s.rpush("lst", {"a", "b", "c"});
        s.sadd("st", {"x", "y"});
        s.hset("hs", {{"name", "madhav"}});
        s.lpop("lst");  // removes "a"
    }
    {
        AOFLogger aof(aof_file);
        InMemoryStorage s(10, &aof);
        replayAOF(s, aof);

        ASSERT_EQ(s.get("str").value, "hello");
        ASSERT_EQ(s.llen("lst").value, "2");       // "b" and "c" remain
        ASSERT_EQ(s.scard("st").value, "2");
        ASSERT_EQ(s.hget("hs", "name").value, "madhav");
    }
    std::remove(aof_file.c_str());
}

TEST(test_aof_rewrite_compaction) {
    const std::string aof_file = "test_aof_rewrite.aof";
    std::remove(aof_file.c_str());
    {
        AOFLogger aof(aof_file);
        InMemoryStorage s(10, &aof);
        // Write 10 redundant commands
        s.set("key", "v1");
        s.set("key", "v2");
        s.set("key", "v3");
        s.set("key", "v4");
        s.set("key", "final");

        // Before rewrite: 5 commands in AOF
        ASSERT_EQ(countRespCommands(aof.readRaw()), (size_t)5);

        // Rewrite compacts to minimal state
        auto commands = s.dumpState();
        ASSERT_TRUE(aof.rewrite(commands));

        ASSERT_EQ(countRespCommands(aof.readRaw()), (size_t)1);  // only 1 SET needed
    }
    // Verify compacted AOF still restores correctly
    {
        AOFLogger aof(aof_file);
        InMemoryStorage s(10, &aof);
        replayAOF(s, aof);
        ASSERT_EQ(s.get("key").value, "final");
    }
    std::remove(aof_file.c_str());
}

#ifndef _WIN32
// While it exists, files are limited to `bytes`: writes past that fail with
// EFBIG, as on a full disk. (SIGXFSZ, which would kill the process, is
// ignored.) The destructor restores both, even when an assertion throws.
//
// The limit applies to every file this process writes, including its own
// output when that is redirected to a file ("./tests > log"). A failed write
// leaves std::cout or std::cerr failed for good, and every later line is
// lost; std::cerr is tied to std::cout, so the logger's expected error
// message alone flushes std::cout. So output is flushed before the limit is
// set, and the streams are cleared after it is lifted. Only what is printed
// meanwhile (the logger's message) can be lost.
struct FileSizeLimit {
    explicit FileSizeLimit(rlim_t bytes) {
        std::cout.flush();
        std::cerr.flush();
        old_handler = std::signal(SIGXFSZ, SIG_IGN);
        getrlimit(RLIMIT_FSIZE, &old_limit);
        rlimit limit = old_limit;
        limit.rlim_cur = bytes;
        setrlimit(RLIMIT_FSIZE, &limit);
    }
    ~FileSizeLimit() {
        setrlimit(RLIMIT_FSIZE, &old_limit);
        std::signal(SIGXFSZ, old_handler);
        std::cout.clear();
        std::cerr.clear();
    }
    void (*old_handler)(int);
    rlimit old_limit;
};
#endif

TEST(test_aof_rewrite_failure_keeps_old_file) {
#ifndef _WIN32
    // A rewrite that fails halfway must leave the AOF as it was. The old
    // rewrite truncated the AOF and then wrote into it, so a full disk or a
    // crash halfway lost data, and the client was still told OK.
    const std::string aof_file = "test_aof_rewrite_fail.aof";
    std::remove(aof_file.c_str());
    AOFLogger aof(aof_file);
    InMemoryStorage s(1000, &aof);
    CommandContext ctx{s, &aof};
    for(int i = 0; i < 200; i++) s.set("key" + std::to_string(i), std::string(100, 'v'));
    const std::string before = aof.readRaw();      // about 26 KB

    std::string reply;
    {
        FileSizeLimit limit(4096);
        reply = executeCommand(ctx, {"BGREWRITEAOF"});
    }
    ASSERT_EQ(reply, "-ERR AOF rewrite failed: cannot write " + aof_file + ".tmp: File too large\r\n");
    ASSERT_TRUE(aof.readRaw() == before);
    ASSERT_FALSE(std::ifstream(aof_file + ".tmp").good());    // the partial file is gone

    s.set("after", "1");            // still logging to the same file
    InMemoryStorage replayed(1000, &aof);
    replayAOF(replayed, aof);
    ASSERT_EQ(replayed.dumpState().size(), (size_t)201);
    std::remove(aof_file.c_str());
#endif
}

TEST(test_aof_failed_writes_wait_and_are_retried) {
#ifndef _WIN32
    // A failed write used to be ignored: its record was missing from the AOF
    // for good. Now what it didn't write waits, later records queue behind it
    // in order, and all of it reaches the file once there is room.
    const std::string aof_file = "test_aof_write_error.aof";
    std::remove(aof_file.c_str());
    AOFLogger aof(aof_file);
    const std::string record = RespParser::array({"SET", "k", std::string(100, 'v')});
    std::string expected;
    {
        FileSizeLimit limit(1000);
        while(aof.log(record)) expected += record;
        expected += record;                         // partly written, the rest waiting
        ASSERT_EQ(aof.readRaw().size(), (size_t)1000);
        ASSERT_FALSE(aof.flushPending());
        ASSERT_EQ(aof.lastWriteError(), "File too large");
        ASSERT_FALSE(aof.log(record));              // waits behind it
        expected += record;
    }
    ASSERT_TRUE(aof.flushPending());                // room again: everything is written
    ASSERT_EQ(aof.lastWriteError(), "");
    ASSERT_TRUE(aof.readRaw() == expected);
    ASSERT_TRUE(aof.log(record));
    std::remove(aof_file.c_str());
#endif
}

TEST(test_aof_rewrite_replaces_failed_writes) {
#ifndef _WIN32
    // What a failed write left waiting belongs at the end of the old file. A
    // rewrite replaces that file with one holding all the data, so it must be
    // dropped: written after the new file's last record it would be garbage.
    const std::string aof_file = "test_aof_rewrite_pending.aof";
    std::remove(aof_file.c_str());
    {
        AOFLogger aof(aof_file);
        InMemoryStorage s(100, &aof);
        s.set("a", "1");
        {
            FileSizeLimit limit(aof.readRaw().size() + 10);
            s.set("b", std::string(100, 'v'));      // 10 bytes written, the rest waiting
            ASSERT_FALSE(aof.flushPending());
        }
        ASSERT_TRUE(aof.rewrite(s.dumpState()));
        ASSERT_TRUE(aof.flushPending());            // nothing waits any more
        s.set("c", "3");
    }
    {
        AOFLogger aof(aof_file);
        InMemoryStorage s(100, &aof);
        auto loaded = replayAOF(s, aof);
        ASSERT_TRUE(loaded.ok);
        ASSERT_EQ(loaded.truncated_bytes, (size_t)0);
        ASSERT_EQ(s.dumpState().size(), (size_t)3);
    }
    std::remove(aof_file.c_str());
#endif
}

TEST(test_aof_deferred_writes_wait_for_flush) {
    // Group commit: in deferred mode (the server's), records are only buffered,
    // and flush() writes them all, in order, with one write()
    const std::string aof_file = "test_aof_deferred.aof";
    std::remove(aof_file.c_str());
    const std::string a = RespParser::array({"SET", "a", "1"});
    const std::string b = RespParser::array({"SET", "b", "2"});
    {
        AOFLogger aof(aof_file);
        aof.setDeferred(true);
        ASSERT_TRUE(aof.log(a));
        ASSERT_TRUE(aof.log(b));
        ASSERT_TRUE(aof.readRaw().empty());         // nothing written yet
        ASSERT_TRUE(aof.flush());
        ASSERT_TRUE(aof.readRaw() == a + b);
        ASSERT_TRUE(aof.flush());                   // nothing left to write
        ASSERT_TRUE(aof.log(a));
        aof.setDeferred(false);                     // writes what is buffered
        ASSERT_TRUE(aof.readRaw() == a + b + a);
        ASSERT_TRUE(aof.log(b));                    // written at once again
        ASSERT_TRUE(aof.readRaw() == a + b + a + b);
        aof.setDeferred(true);
        ASSERT_TRUE(aof.log(a));
    }                                               // the destructor writes it
    AOFLogger aof(aof_file);
    ASSERT_TRUE(aof.readRaw() == a + b + a + b + a);
    std::remove(aof_file.c_str());
}

TEST(test_aof_deferred_write_errors) {
#ifndef _WIN32
    // A flush that fails (a full disk) keeps what it didn't write, in order,
    // as an immediate write does, and writes it all once there is room
    const std::string aof_file = "test_aof_deferred_error.aof";
    std::remove(aof_file.c_str());
    AOFLogger aof(aof_file);
    aof.setDeferred(true);
    const std::string record = RespParser::array({"SET", "k", std::string(100, 'v')});
    std::string expected;
    for(int i = 0; i < 20; i++) {                   // 128 bytes each
        ASSERT_TRUE(aof.log(record));
        expected += record;
    }
    {
        FileSizeLimit limit(1000);
        ASSERT_FALSE(aof.flush());
        ASSERT_EQ(aof.readRaw().size(), (size_t)1000);
        ASSERT_FALSE(aof.flushPending());
        ASSERT_EQ(aof.lastWriteError(), "File too large");
        ASSERT_FALSE(aof.log(record));              // buffered behind the rest
        expected += record;
    }
    ASSERT_TRUE(aof.flushPending());                // room again: everything is written
    ASSERT_TRUE(aof.readRaw() == expected);
    ASSERT_EQ(aof.lastWriteError(), "");
    std::remove(aof_file.c_str());
#endif
}

TEST(test_aof_rewrite_drops_buffered_records) {
    // A rewrite writes a snapshot that already includes the effect of every
    // record still buffered. Those records must not be written after it:
    // replay would apply them twice, and an RPUSH twice is a wrong value.
    const std::string aof_file = "test_aof_rewrite_buffered.aof";
    std::remove(aof_file.c_str());
    {
        AOFLogger aof(aof_file);
        aof.setDeferred(true);
        InMemoryStorage s(100, &aof);
        s.rpush("list", {"x"});                     // buffered, and in the snapshot below
        ASSERT_TRUE(aof.rewrite(s.dumpState()));
        s.rpush("list", {"y"});                     // after the rewrite: must be kept
        ASSERT_TRUE(aof.flush());
    }
    {
        AOFLogger aof(aof_file);
        InMemoryStorage s(100, &aof);
        ASSERT_TRUE(replayAOF(s, aof).ok);
        ASSERT_EQ(s.llen("list").value, "2");       // x, y; not x, x, y
    }
    std::remove(aof_file.c_str());
}

TEST(test_aof_fsync_always_syncs_each_write_or_group) {
    // appendfsync always: a sync after every write, so before any reply. With
    // group commit the server writes once per pass, so one sync covers every
    // command of the pass: that is what makes "always" affordable.
    const std::string aof_file = "test_aof_fsync_always.aof";
    std::remove(aof_file.c_str());
    const std::string record = RespParser::array({"SET", "k", "v"});
    {
        AOFLogger aof(aof_file);
        aof.setFsyncPolicy(AOFLogger::FsyncPolicy::Always);
        ASSERT_TRUE(aof.log(record));
        ASSERT_TRUE(aof.log(record));
        ASSERT_EQ(aof.syncs(), (size_t)2);          // one per write
        aof.setDeferred(true);
        for(int i = 0; i < 3; i++) ASSERT_TRUE(aof.log(record));
        ASSERT_EQ(aof.syncs(), (size_t)2);          // buffered: nothing to sync yet
        ASSERT_TRUE(aof.flush());
        ASSERT_EQ(aof.syncs(), (size_t)3);          // one write, one sync, for all three
        ASSERT_TRUE(aof.flush());
        ASSERT_EQ(aof.syncs(), (size_t)3);          // nothing new: no sync
        ASSERT_FALSE(aof.failedForGood());
    }
    {
        AOFLogger aof(aof_file);                    // no: the OS decides
        aof.setFsyncPolicy(AOFLogger::FsyncPolicy::No);
        ASSERT_TRUE(aof.log(record));
        ASSERT_EQ(aof.syncs(), (size_t)0);
        ASSERT_EQ(aof.readRaw().size(), 6 * record.size());
    }
    std::remove(aof_file.c_str());
}

TEST(test_aof_fsync_everysec_syncs_in_the_background) {
    // appendfsync everysec: a background thread syncs about once a second,
    // and only if something was written since the last sync
    const std::string aof_file = "test_aof_fsync_everysec.aof";
    std::remove(aof_file.c_str());
    AOFLogger aof(aof_file);
    aof.setFsyncPolicy(AOFLogger::FsyncPolicy::EverySecond);
    ASSERT_TRUE(aof.log(RespParser::array({"SET", "k", "v"})));
    ASSERT_EQ(aof.syncs(), (size_t)0);              // not by the write itself
    auto deadline = std::chrono::steady_clock::now() + std::chrono::seconds(3);
    while(aof.syncs() == 0 && std::chrono::steady_clock::now() < deadline) {
        std::this_thread::sleep_for(std::chrono::milliseconds(20));
    }
    ASSERT_EQ(aof.syncs(), (size_t)1);              // within about a second
    std::this_thread::sleep_for(std::chrono::milliseconds(1500));
    ASSERT_EQ(aof.syncs(), (size_t)1);              // nothing new: no sync
    std::remove(aof_file.c_str());
}

TEST(test_aof_fsync_always_write_error_is_fatal) {
#ifndef _WIN32
    // With "always", a reply must mean the write is on the disk. A write that
    // fails breaks that promise for good, so the server must stop (Redis exits)
    const std::string aof_file = "test_aof_fsync_always_error.aof";
    std::remove(aof_file.c_str());
    AOFLogger aof(aof_file);
    aof.setFsyncPolicy(AOFLogger::FsyncPolicy::Always);
    {
        FileSizeLimit limit(100);
        ASSERT_FALSE(aof.log(RespParser::array({"SET", "k", std::string(200, 'v')})));
    }
    ASSERT_TRUE(aof.failedForGood());
    ASSERT_EQ(aof.lastWriteError(), "File too large");
    std::remove(aof_file.c_str());
#endif
}

TEST(test_aof_no_log_on_failed_ops) {
    const std::string aof_file = "test_aof_nolog.aof";
    std::remove(aof_file.c_str());
    {
        AOFLogger aof(aof_file);
        InMemoryStorage s(10, &aof);
        s.set("key", "val");
        s.del("nonexistent");       // fails — should NOT be logged
        s.get("nonexistent");       // read — should NOT be logged
        s.lpush("key", {"oops"});   // WRONG_TYPE — should NOT be logged

        ASSERT_EQ(countRespCommands(aof.readRaw()), (size_t)1);  // only the successful SET
    }
    std::remove(aof_file.c_str());
}

// Every record in an AOF, parsed
std::vector<std::vector<std::string>> aofRecords(const std::string& raw) {
    std::vector<std::vector<std::string>> records;
    size_t pos = 0;
    while(pos < raw.size()) {
        auto parsed = RespParser::parse(std::string_view(raw).substr(pos));
        if(parsed.status != RespParser::ParseStatus::Ok) break;
        pos += parsed.consumed;
        if(!parsed.args.empty()) records.push_back(parsed.args);
    }
    return records;
}

// Writes `records` as an AOF file, as if the server had logged them
void writeAof(const std::string& path, const std::vector<std::vector<std::string>>& records) {
    std::ofstream out(path, std::ios::binary | std::ios::trunc);
    for(const auto& record : records) out << RespParser::array(record);
}

TEST(test_aof_rewrite_preserves_ttl) {
    // dumpState() must keep each key's expiry: a string's in its SET record,
    // so one record holds both
    const std::string aof_file = "test_aof_ttl.aof";
    std::remove(aof_file.c_str());
    {
        AOFLogger aof(aof_file);
        InMemoryStorage s(10, &aof);
        s.set("persistent", "no_ttl");
        s.set("expiring", "has_ttl", 300);  // 5 minute TTL
        s.rpush("list", {"a"});
        s.expire("list", 300);

        // Rewrite compacts the AOF
        auto commands = s.dumpState();
        ASSERT_TRUE(aof.rewrite(commands));

        bool found_set = false, found_list_expiry = false;
        for(const auto& r : aofRecords(aof.readRaw())) {
            if(r.size() == 5 && r[0] == "SET" && r[1] == "expiring" && r[3] == "PXAT") found_set = true;
            if(r.size() == 3 && r[0] == "PEXPIREAT" && r[1] == "list") found_list_expiry = true;
        }
        ASSERT_TRUE(found_set);
        ASSERT_TRUE(found_list_expiry);
    }
    // Verify replaying compacted AOF restores TTL
    {
        AOFLogger aof(aof_file);
        InMemoryStorage s(10, &aof);
        replayAOF(s, aof);

        Result r = s.ttl("persistent");
        ASSERT_EQ(r.value, "-1");  // no TTL

        r = s.ttl("expiring");
        ASSERT_TRUE(r.success);
        int remaining = std::stoi(r.value);
        ASSERT_TRUE(remaining > 0);  // TTL survived rewrite + replay
        ASSERT_TRUE(std::stoi(s.ttl("list").value) > 0);
    }
    std::remove(aof_file.c_str());
}

TEST(test_aof_logs_absolute_expiry_times) {
    const std::string aof_file = "test_aof_pxat.aof";
    std::remove(aof_file.c_str());
    {
        AOFLogger aof(aof_file);
        InMemoryStorage s(10, &aof);
        int64_t before = InMemoryStorage::unixTimeMs();
        s.set("k", "v", 10);
        s.expire("k", 20);
        int64_t after = InMemoryStorage::unixTimeMs();

        auto records = aofRecords(aof.readRaw());
        ASSERT_EQ(records.size(), (size_t)2);
        ASSERT_EQ(records[0].size(), (size_t)5);
        ASSERT_EQ(records[0][0], "SET");
        ASSERT_EQ(records[0][3], "PXAT");
        int64_t at = std::stoll(records[0][4]);
        ASSERT_TRUE(at >= before + 10000 && at <= after + 10000);
        ASSERT_EQ(records[1][0], "PEXPIREAT");
        at = std::stoll(records[1][2]);
        ASSERT_TRUE(at >= before + 20000 && at <= after + 20000);
        ASSERT_EQ(s.ttl("k").value, "20");      // rounded to the nearest second, as Redis does
    }
    std::remove(aof_file.c_str());
}

int64_t wallMinusMonotonicMs();     // defined with the randomized replay test below

// One run of test_aof_expiry_is_absolute. False if the wall clock was stepped
// during it: the AOF holds wall-clock times, but the wait is on the monotonic
// clock, so a step shifts the result and the run proves nothing.
bool absoluteExpiryHolds() {
    const std::string aof_file = "test_aof_absolute.aof";
    std::remove(aof_file.c_str());
    const int64_t offset = wallMinusMonotonicMs();
    {
        AOFLogger aof(aof_file);
        InMemoryStorage s(10, &aof);
        int64_t soon = InMemoryStorage::unixTimeMs() + 200;
        s.setExpiringAt("setex", "v", soon);
        s.set("expire", "v");
        s.expireAt("expire", soon);
        s.setExpiringAt("extended", "v", soon);     // its first TTL passes before the restart,
        s.expire("extended", 100);                  // but a later record extends it
        s.set("long", "v", 100);
    }
    std::this_thread::sleep_for(std::chrono::milliseconds(1100));
    // As in checkReplayMatchesLive: beyond 10 ms, the wall clock was stepped
    if(std::llabs(wallMinusMonotonicMs() - offset) > 10) {
        std::remove(aof_file.c_str());
        return false;
    }
    {
        AOFLogger aof(aof_file);
        InMemoryStorage s(10, &aof);
        replayAOF(s, aof);
        ASSERT_FALSE(s.get("setex").success);
        ASSERT_FALSE(s.get("expire").success);
        ASSERT_TRUE(s.get("extended").success);
        int extended = std::stoi(s.ttl("extended").value);
        ASSERT_TRUE(extended >= 97 && extended <= 99);
        int remaining = std::stoi(s.ttl("long").value);
        ASSERT_TRUE(remaining >= 97 && remaining <= 99);
    }
    std::remove(aof_file.c_str());
    return true;
}

TEST(test_aof_expiry_is_absolute) {
    // TTLs used to be logged as relative seconds ("SETEX k 1 v", "EXPIRE k 1"),
    // so every restart gave keys their full TTL again, even keys that had
    // already expired. They must expire at the same moment after a restart.
    //
    // WSL2 steps the wall clock when it resyncs (its journal logs "Time
    // jumped backwards", and systemd-timesyncd steps it right after WSL
    // starts). 200 ms TTLs and a 1.1 s wait left a 900 ms margin, and a step
    // still broke it once, on 2026-11-04, a minute after WSL started. So a
    // run during which the clock was stepped doesn't count, and runs again.
    for(int attempt = 0; attempt < 5; attempt++) {
        if(absoluteExpiryHolds()) return;
    }
    throw std::runtime_error("the wall clock was stepped during 5 runs in a row");
}

TEST(test_aof_old_relative_records_still_load) {
    // AOFs written before expiry times became absolute hold SETEX and EXPIRE
    // records. They still load, with the TTL counted from the replay.
    const std::string aof_file = "test_aof_old_format.aof";
    writeAof(aof_file, {{"SETEX", "a", "100", "v"}, {"SET", "b", "v"}, {"EXPIRE", "b", "100"}});
    {
        AOFLogger aof(aof_file);
        InMemoryStorage s(10, &aof);
        replayAOF(s, aof);
        ASSERT_EQ(s.get("a").value, "v");
        ASSERT_EQ(s.ttl("a").value, "100");
        ASSERT_EQ(s.ttl("b").value, "100");
    }
    std::remove(aof_file.c_str());
}

TEST(test_aof_rewrite_keeps_ttl_under_a_second) {
    // A rewrite used to write a key's TTL in whole seconds, and nothing at all
    // when under a second was left: the key came back without a TTL, forever.
    const std::string aof_file = "test_aof_short_ttl.aof";
    std::remove(aof_file.c_str());
    {
        AOFLogger aof(aof_file);
        InMemoryStorage s(10, &aof);
        s.set("k", "v", 1);
        std::this_thread::sleep_for(std::chrono::milliseconds(500));
        ASSERT_TRUE(aof.rewrite(s.dumpState()));
    }
    {
        AOFLogger aof(aof_file);
        InMemoryStorage s(10, &aof);
        replayAOF(s, aof);
        ASSERT_TRUE(s.get("k").success);
        ASSERT_TRUE(s.ttl("k").value != "-1");
        std::this_thread::sleep_for(std::chrono::milliseconds(600));
        ASSERT_FALSE(s.get("k").success);
    }
    std::remove(aof_file.c_str());
}

TEST(test_aof_eviction_is_logged) {
    // Capacity 2: the live server evicts B, because A was read after it. GETs
    // aren't logged, so replay used to evict A instead: a restart brought back a
    // key the server had dropped and lost one it still had.
    const std::string aof_file = "test_aof_eviction.aof";
    std::remove(aof_file.c_str());
    {
        AOFLogger aof(aof_file);
        InMemoryStorage s(2, &aof);
        s.set("A", "1");
        s.set("B", "2");
        s.get("A");
        s.set("C", "3");
        ASSERT_TRUE(s.exists("A").success);
        ASSERT_FALSE(s.exists("B").success);
    }
    {
        AOFLogger aof(aof_file);
        InMemoryStorage s(2, &aof);
        replayAOF(s, aof);
        ASSERT_TRUE(s.exists("A").success);
        ASSERT_FALSE(s.exists("B").success);
        ASSERT_TRUE(s.exists("C").success);
    }
    std::remove(aof_file.c_str());
}

TEST(test_aof_lazy_expiry_is_logged) {
    // The live server removes the expired string and makes k a list. Replay
    // doesn't expire anything until loading is done, so without a logged DEL
    // the string was still there and LPUSH failed with WRONGTYPE: k was lost.
    const std::string aof_file = "test_aof_lazy_expiry.aof";
    std::remove(aof_file.c_str());
    {
        AOFLogger aof(aof_file);
        InMemoryStorage s(10, &aof);
        CommandContext ctx{s};
        executeCommand(ctx, {"SET", "k", "v", "PX", "50"});
        std::this_thread::sleep_for(std::chrono::milliseconds(100));
        ASSERT_EQ(executeCommand(ctx, {"LPUSH", "k", "x"}), ":1\r\n");
    }
    {
        AOFLogger aof(aof_file);
        InMemoryStorage s(10, &aof);
        replayAOF(s, aof);
        ASSERT_EQ(s.type("k").value, "list");
        ASSERT_EQ(s.llen("k").value, "1");
    }
    std::remove(aof_file.c_str());
}

TEST(test_aof_replay_into_smaller_capacity) {
    // Written with room for 10 keys, replayed with room for 2. Evicting during
    // replay would drop L at "SET C" and then rebuild it from "RPUSH L b" alone,
    // a wrong value rather than a missing one. Replay loads everything and then
    // evicts down to the capacity, logging those evictions too.
    const std::string aof_file = "test_aof_smaller.aof";
    std::remove(aof_file.c_str());
    {
        AOFLogger aof(aof_file);
        InMemoryStorage s(10, &aof);
        s.rpush("L", {"a"});
        s.set("B", "1");
        s.set("C", "1");
        s.rpush("L", {"b"});
    }
    for(int restart = 0; restart < 2; restart++) {
        AOFLogger aof(aof_file);
        InMemoryStorage s(2, &aof);
        replayAOF(s, aof);
        ASSERT_EQ(s.lrange("L", 0, -1).values, (std::vector<std::string>{"a", "b"}));
        ASSERT_FALSE(s.exists("B").success);
        ASSERT_TRUE(s.exists("C").success);
    }
    std::remove(aof_file.c_str());
}

// One key as a rewrite records it: the record that recreates it, with set
// members and hash fields sorted (their order is unspecified), and its expiry
// as Unix milliseconds, or -1 if it has none
struct KeyState {
    std::vector<std::string> record;
    int64_t expiry = -1;
};

std::map<std::string, KeyState> snapshot(const InMemoryStorage& s) {
    std::map<std::string, KeyState> keys;
    for(const auto& raw : s.dumpState()) {
        auto args = RespParser::parse(raw).args;
        KeyState& state = keys[args[1]];
        if(args[0] == "PEXPIREAT") {
            state.expiry = std::stoll(args[2]);
            continue;
        }
        if(args[0] == "SET" && args.size() == 5) {     // SET key value PXAT ms
            state.expiry = std::stoll(args[4]);
            args.resize(3);
        }
        std::vector<std::string> contents(args.begin() + 2, args.end());
        if(args[0] == "SADD") std::sort(contents.begin(), contents.end());
        if(args[0] == "HSET") {
            std::vector<std::pair<std::string, std::string>> fields;
            for(size_t i = 0; i + 1 < contents.size(); i += 2) fields.emplace_back(contents[i], contents[i + 1]);
            std::sort(fields.begin(), fields.end());
            contents.clear();
            for(const auto& [f, v] : fields) { contents.push_back(f); contents.push_back(v); }
        }
        state.record = {args[0]};
        state.record.insert(state.record.end(), contents.begin(), contents.end());
    }
    return keys;
}

std::string describe(const std::map<std::string, KeyState>& keys, const std::string& key) {
    auto it = keys.find(key);
    if(it == keys.end()) return "(missing)";
    std::string text;
    for(const auto& part : it->second.record) text += part + " ";
    return text + "expiry " + std::to_string(it->second.expiry);
}

// The wall clock minus the monotonic clock, in ms. It changes when the wall
// clock is stepped: WSL2 steps it every 30 s to follow Windows, measured by up
// to 341 ms.
int64_t wallMinusMonotonicMs() {
    using namespace std::chrono;
    return InMemoryStorage::unixTimeMs() -
           duration_cast<milliseconds>(steady_clock::now().time_since_epoch()).count();
}

// Runs `ops` random commands, through the dispatcher the server uses, against 8
// keys in room for 5, with short and long TTLs, reads that touch the LRU order
// and the odd rewrite. Then replays the AOF into a new instance and checks it
// holds exactly what the live one holds.
//
// Expiry is logged as wall-clock time but kept in memory on the monotonic
// clock. If the wall clock is stepped during the run, replay legitimately
// differs from the live data (as designed: see the README's trade-offs): a key
// that expired live can come back with time left, and expiry times shift by the
// step. So a mismatch is a failure only if the wall clock held steady; if it
// was stepped, this returns false and the caller runs the seed again. Measured
// after every command, so a step anywhere in the run is seen.
bool checkReplayMatchesLive(unsigned seed, int ops, EvictionPolicy policy) {
    const std::string aof_file = "test_aof_random.aof";
    std::remove(aof_file.c_str());
    std::mt19937 rng(seed);
    auto pick = [&](unsigned n) { return static_cast<int>(rng() % n); };
    std::map<std::string, KeyState> live, replayed;

    int64_t lowest_offset = wallMinusMonotonicMs(), highest_offset = lowest_offset;
    auto trackClock = [&] {
        int64_t offset = wallMinusMonotonicMs();
        lowest_offset = std::min(lowest_offset, offset);
        highest_offset = std::max(highest_offset, offset);
    };
    {
        AOFLogger aof(aof_file);
        InMemoryStorage s(5, &aof, policy);
        CommandContext ctx{s, &aof};
        for(int i = 0; i < ops; i++) {
            std::string key = "k" + std::to_string(pick(8));
            std::string value(1, static_cast<char>('a' + pick(4)));
            std::string other = "k" + std::to_string(pick(8));
            switch(pick(23)) {
                case 0:  executeCommand(ctx, {"SET", key, value}); break;
                case 1:  executeCommand(ctx, {"SET", key, value, "PX", std::to_string(1 + pick(20))}); break;
                case 2:  executeCommand(ctx, {"SET", key, value, "EX", "1000"}); break;
                case 3:
                case 4:  executeCommand(ctx, {"GET", key}); break;
                case 5:  executeCommand(ctx, {"DEL", key}); break;
                case 6:  executeCommand(ctx, {"EXISTS", key}); break;
                case 7:  executeCommand(ctx, {"EXPIRE", key, "1000"}); break;
                case 8:  executeCommand(ctx, {"PEXPIREAT", key,     // up to 10 ms ago, or soon
                             std::to_string(InMemoryStorage::unixTimeMs() + pick(30) - 10)}); break;
                case 9:  executeCommand(ctx, {"LPUSH", key, value, value}); break;
                case 10: executeCommand(ctx, {"RPOP", key}); break;
                case 11: executeCommand(ctx, {"SADD", key, value}); break;
                case 12: executeCommand(ctx, {"SREM", key, value}); break;
                case 13: executeCommand(ctx, {"HSET", key, value, std::to_string(i)}); break;
                case 14: executeCommand(ctx, {"HDEL", key, value}); break;
                case 15: if(pick(25) == 0) executeCommand(ctx, {"BGREWRITEAOF"}); break;
                case 16: executeCommand(ctx, {"SET", key, std::to_string(pick(5))}); break;   // for INCR
                case 17: executeCommand(ctx, {"INCR", key}); break;
                case 18: executeCommand(ctx, {pick(2) ? "INCRBY" : "DECRBY", key, std::to_string(pick(7) - 3)}); break;
                case 19: executeCommand(ctx, {"DEL", key, other, "k" + std::to_string(pick(8))}); break;
                case 20: executeCommand(ctx, {"EXISTS", key, other}); break;
                case 21: executeCommand(ctx, {"MSET", key, value, other, std::to_string(i),     // up to 3 new keys
                                              "k" + std::to_string(pick(8)), value}); break;
                case 22: executeCommand(ctx, {"MGET", key, other}); break;
            }
            trackClock();
            if(i % 40 == 0) std::this_thread::sleep_for(std::chrono::milliseconds(3));
        }
        // Let every short TTL pass, so none expires between the two snapshots
        std::this_thread::sleep_for(std::chrono::milliseconds(40));
        live = snapshot(s);
        trackClock();
    }
    {
        AOFLogger aof(aof_file);
        InMemoryStorage s(5, &aof, policy);
        auto loaded = replayAOF(s, aof);
        if(!loaded.ok || loaded.truncated_bytes > 0) {
            throw std::runtime_error("seed " + std::to_string(seed) + ": the AOF didn't load cleanly: " + loaded.error);
        }
        replayed = snapshot(s);
        trackClock();
    }
    std::remove(aof_file.c_str());

    // Reading the two clocks a moment apart, and to the millisecond, moves the
    // offset by a ms or so; more than this is a step of the wall clock
    constexpr int64_t kClockJitterMs = 10;
    bool clock_stepped = highest_offset - lowest_offset > kClockJitterMs;

    std::map<std::string, KeyState> all = live;
    all.insert(replayed.begin(), replayed.end());
    for(const auto& [key, unused] : all) {
        auto l = live.find(key), r = replayed.find(key);
        bool same = l != live.end() && r != replayed.end() && l->second.record == r->second.record &&
                    (l->second.expiry == -1) == (r->second.expiry == -1) &&
                    std::llabs(l->second.expiry - r->second.expiry) <= 50;   // clock reads differ by a ms or so
        if(same) continue;
        if(clock_stepped) return false;     // not a valid run: the caller runs it again
        throw std::runtime_error("seed " + std::to_string(seed) +
                                 (policy == EvictionPolicy::SIEVE ? " (sieve)" : " (lru)") + ", key " + key + ": live " +
                                 describe(live, key) + ", replayed " + describe(replayed, key));
    }
    return true;
}

TEST(test_aof_replay_matches_live_randomized) {
    // RANDOM_TEST_SEEDS=<n> runs more seeds than the default 4 (each ~0.2 s)
    unsigned seeds = 4;
    if(const char* n = std::getenv("RANDOM_TEST_SEEDS")) seeds = static_cast<unsigned>(std::atoi(n));
    // Both policies: which key an eviction picks decides where its DEL lands
    // in the AOF, and LRU alone hid an ordering bug SIEVE showed (MSET)
    for(EvictionPolicy policy : {EvictionPolicy::LRU, EvictionPolicy::SIEVE})
    for(unsigned seed = 1; seed <= seeds; seed++) {
        // A run that mismatched while the wall clock was stepped proves nothing
        // either way; the same seed (the same commands) runs again. WSL2 steps
        // the clock every 30 s and a run takes well under a second, so a rerun
        // nearly always has a steady clock.
        int attempts = 1;
        while(!checkReplayMatchesLive(seed, 2500, policy)) {
            if(++attempts > 5) {
                throw std::runtime_error("seed " + std::to_string(seed) +
                                         ": the wall clock was stepped during 5 runs in a row");
            }
        }
    }
}

TEST(test_aof_replay_uses_command_table) {
    // Replay runs records through the same table as client commands, so names
    // are case-insensitive for both. The old replay compared names
    // case-sensitively and silently skipped "set".
    const std::string aof_file = "test_aof_table.aof";
    writeAof(aof_file, {{"set", "a", "1"}, {"Rpush", "l", "x", "y"}});
    {
        AOFLogger aof(aof_file);
        InMemoryStorage s(10, &aof);
        auto loaded = replayAOF(s, aof);
        ASSERT_TRUE(loaded.ok);
        ASSERT_EQ(loaded.commands, (size_t)2);
        ASSERT_EQ(s.get("a").value, "1");
        ASSERT_EQ(s.llen("l").value, "2");
        ASSERT_EQ(countRespCommands(aof.readRaw()), (size_t)2);   // nothing logged again
    }
    std::remove(aof_file.c_str());
}

void writeRaw(const std::string& path, const std::string& bytes) {
    std::ofstream(path, std::ios::binary | std::ios::trunc) << bytes;
}

TEST(test_aof_replay_cuts_incomplete_last_record) {
    // A crash while writing "SET b 2" left part of it at the end. Replay used to
    // stop there and leave it, so the next records were appended after it and,
    // at the next start, read as its missing part: lost.
    const std::string aof_file = "test_aof_incomplete.aof";
    const std::string partial = "*3\r\n$3\r\nSET\r\n$1\r\nb\r\n$1";
    writeRaw(aof_file, RespParser::array({"SET", "a", "1"}) + partial);
    {
        AOFLogger aof(aof_file);
        InMemoryStorage s(10, &aof);
        auto loaded = replayAOF(s, aof);
        ASSERT_TRUE(loaded.ok);
        ASSERT_EQ(loaded.commands, (size_t)1);
        ASSERT_EQ(loaded.truncated_bytes, partial.size());
        ASSERT_EQ(aof.readRaw(), RespParser::array({"SET", "a", "1"}));
        s.set("c", "3");
    }
    {
        AOFLogger aof(aof_file);
        InMemoryStorage s(10, &aof);
        auto loaded = replayAOF(s, aof);
        ASSERT_TRUE(loaded.ok);
        ASSERT_EQ(loaded.truncated_bytes, (size_t)0);
        ASSERT_EQ(s.get("a").value, "1");
        ASSERT_EQ(s.get("c").value, "3");
    }
    std::remove(aof_file.c_str());
}

TEST(test_aof_replay_refuses_damage_before_the_end) {
    // Replay used to stop at the first bad record and start with what came
    // before it, silently dropping everything after. And since only write
    // commands are logged, any other command means the file is damaged too.
    const std::string aof_file = "test_aof_damaged.aof";
    const std::string good = RespParser::array({"SET", "a", "1"});
    const std::string at = std::to_string(good.size());
    const std::vector<std::pair<std::string, std::string>> cases = {
        {"*2\r\n$3\r\nGET\r\nxx\r\n", "expected '$', got 'x'"},
        {RespParser::array({"GET", "a"}), "unexpected command 'GET'"},
        {RespParser::array({"NOSUCH"}), "unexpected command 'NOSUCH'"},
        {RespParser::array({"SET", "b"}), "unexpected command 'SET'"},      // too few arguments
    };
    for(const auto& [bad, reason] : cases) {
        writeRaw(aof_file, good + bad + good);
        AOFLogger aof(aof_file);
        InMemoryStorage s(10, &aof);
        auto loaded = replayAOF(s, aof);
        ASSERT_FALSE(loaded.ok);
        ASSERT_TRUE(loaded.error.find("damaged at byte " + at + " (" + reason + ")") != std::string::npos);
        ASSERT_TRUE(loaded.error.find("truncate -s " + at + " " + aof_file) != std::string::npos);
        ASSERT_EQ(aof.readRaw(), good + bad + good);     // left as it was
    }
    std::remove(aof_file.c_str());
}

TEST(test_aof_values_with_spaces) {
    // THIS TEST would FAIL with the old plain-text AOF format.
    // RESP format is binary-safe — length-prefixed, so spaces are preserved.
    const std::string aof_file = "test_aof_spaces.aof";
    std::remove(aof_file.c_str());
    {
        AOFLogger aof(aof_file);
        InMemoryStorage s(10, &aof);
        s.set("greeting", "hello world");   // value with space
        s.set("quote", "to be or not to be");
        s.rpush("words", {"foo bar", "baz qux"});
        s.hset("user", {{"bio", "loves c++"}});
    }
    {
        AOFLogger aof(aof_file);
        InMemoryStorage s(10, &aof);
        replayAOF(s, aof);

        ASSERT_EQ(s.get("greeting").value, "hello world");
        ASSERT_EQ(s.get("quote").value, "to be or not to be");

        auto lr = s.lrange("words", 0, -1);
        ASSERT_EQ(lr.values.size(), (size_t)2);
        ASSERT_EQ(lr.values[0], "foo bar");
        ASSERT_EQ(lr.values[1], "baz qux");

        ASSERT_EQ(s.hget("user", "bio").value, "loves c++");
    }
    std::remove(aof_file.c_str());
}

// ==================== Command Table ====================
// The dispatcher the server uses, called directly: no sockets involved.

TEST(test_dispatch_is_case_insensitive) {
    InMemoryStorage s(10);
    CommandContext ctx{s};
    ASSERT_EQ(executeCommand(ctx, {"set", "k", "v"}), "+OK\r\n");
    ASSERT_EQ(executeCommand(ctx, {"GeT", "k"}), "$1\r\nv\r\n");
    ASSERT_EQ(executeCommand(ctx, {"GET", "missing"}), "$-1\r\n");
}

TEST(test_dispatch_checks_arity) {
    InMemoryStorage s(10);
    CommandContext ctx{s};
    ASSERT_EQ(executeCommand(ctx, {"GET"}), "-ERR wrong number of arguments for 'get' command\r\n");
    ASSERT_EQ(executeCommand(ctx, {"get", "a", "b"}),
              "-ERR wrong number of arguments for 'get' command\r\n");
    ASSERT_EQ(executeCommand(ctx, {"LPUSH", "k"}),
              "-ERR wrong number of arguments for 'lpush' command\r\n");
    ASSERT_EQ(executeCommand(ctx, {"HSET", "h", "f", "v", "g"}),   // field without a value
              "-ERR wrong number of arguments for 'hset' command\r\n");
    ASSERT_FALSE(s.exists("k").success);    // nothing ran
    ASSERT_FALSE(s.exists("h").success);
}

TEST(test_dispatch_unknown_command) {
    InMemoryStorage s(10);
    CommandContext ctx{s};
    // Redis 7.0.15's replies to the same commands, byte for byte
    const std::string prefix = "-ERR unknown command '";
    ASSERT_EQ(executeCommand(ctx, {"NOPE"}), prefix + "NOPE', with args beginning with: \r\n");
    ASSERT_EQ(executeCommand(ctx, {"NOPE", "a", "b"}), prefix + "NOPE', with args beginning with: 'a' 'b' \r\n");
    // Longer than any command: rejected without upper-casing a copy; 128 bytes quoted
    ASSERT_EQ(executeCommand(ctx, {std::string(1000, 'x')}),
              prefix + std::string(128, 'x') + "', with args beginning with: \r\n");
    // Arguments are quoted until 128 bytes of them are written
    ASSERT_EQ(executeCommand(ctx, {"NOPE", std::string(200, 'x')}),
              prefix + "NOPE', with args beginning with: '" + std::string(128, 'x') + "' \r\n");
    std::vector<std::string> many(21, "abcdefghij");
    many[0] = "NOPE";
    std::string ten;
    for(int i = 0; i < 10; i++) ten += "'abcdefghij' ";
    ASSERT_EQ(executeCommand(ctx, many), prefix + "NOPE', with args beginning with: " + ten + "\r\n");
    // Each part stops at a NUL byte, as C's %s does; line breaks become spaces
    ASSERT_EQ(executeCommand(ctx, {std::string("NO\0PE", 5), std::string("a\0b", 3)}),
              prefix + "NO', with args beginning with: 'a' \r\n");
    ASSERT_EQ(executeCommand(ctx, {"NOPE", "line\r\nbreak"}),
              prefix + "NOPE', with args beginning with: 'line  break' \r\n");
    ASSERT_TRUE(lookupCommand("\xff\xfe") == nullptr);
}

TEST(test_dispatch_replies) {
    InMemoryStorage s(10);
    CommandContext ctx{s, nullptr, 3};
    ASSERT_EQ(executeCommand(ctx, {"RPUSH", "l", "a", "b"}), ":2\r\n");
    ASSERT_EQ(executeCommand(ctx, {"LRANGE", "l", "0", "-1"}), "*2\r\n$1\r\na\r\n$1\r\nb\r\n");
    ASSERT_EQ(executeCommand(ctx, {"GET", "l"}),
              "-WRONGTYPE Operation against a key holding the wrong kind of value\r\n");
    ASSERT_EQ(executeCommand(ctx, {"TYPE", "l"}), "+list\r\n");
    ASSERT_EQ(executeCommand(ctx, {"TTL", "missing"}), ":-2\r\n");
    ASSERT_TRUE(executeCommand(ctx, {"INFO"}).find("connected_clients:3\r\n") != std::string::npos);
    ASSERT_EQ(executeCommand(ctx, {"BGREWRITEAOF"}).substr(0, 5), "-ERR ");   // AOF is off
}

TEST(test_dispatch_appends_replies) {
    // The server passes a client's output buffer, which can still hold replies
    // the socket hasn't taken: a reply must be appended, never replace them
    InMemoryStorage s(10);
    CommandContext ctx{s};
    std::string out = "+earlier reply\r\n";
    executeCommand(ctx, {"SET", "k", std::string(100, 'v')}, out);
    executeCommand(ctx, {"GET", "k"}, out);
    executeCommand(ctx, {"GET", "missing"}, out);
    executeCommand(ctx, {"LPUSH", "k", "x"}, out);       // wrong type
    executeCommand(ctx, {"NOSUCH"}, out);
    ASSERT_EQ(out, "+earlier reply\r\n+OK\r\n$100\r\n" + std::string(100, 'v') + "\r\n$-1\r\n"
                   "-WRONGTYPE Operation against a key holding the wrong kind of value\r\n"
                   "-ERR unknown command 'NOSUCH', with args beginning with: \r\n");
}

TEST(test_dispatch_ping) {
    // Redis 7.0.15's replies: a message comes back as a bulk string
    InMemoryStorage s(10);
    CommandContext ctx{s};
    ASSERT_EQ(executeCommand(ctx, {"PING"}), "+PONG\r\n");
    ASSERT_EQ(executeCommand(ctx, {"PING", "hi"}), "$2\r\nhi\r\n");
    ASSERT_EQ(executeCommand(ctx, {"PING", ""}), "$0\r\n\r\n");
    ASSERT_EQ(executeCommand(ctx, {"PING", "a", "b"}), "-ERR wrong number of arguments for 'ping' command\r\n");
}

TEST(test_dispatch_quit_closes_connection) {
    InMemoryStorage s(10);
    CommandContext ctx{s};
    ASSERT_EQ(executeCommand(ctx, {"PING"}), "+PONG\r\n");
    ASSERT_FALSE(ctx.close_connection);
    ASSERT_EQ(executeCommand(ctx, {"quit"}), "+OK\r\n");
    ASSERT_TRUE(ctx.close_connection);
}

TEST(test_dispatch_set_options) {
    InMemoryStorage s(10);
    CommandContext ctx{s};
    int64_t now = InMemoryStorage::unixTimeMs();
    ASSERT_EQ(executeCommand(ctx, {"SET", "ex", "v", "EX", "100"}), "+OK\r\n");
    ASSERT_EQ(s.ttl("ex").value, "100");
    ASSERT_EQ(executeCommand(ctx, {"SET", "px", "v", "px", "100000"}), "+OK\r\n");  // was ignored
    ASSERT_EQ(s.ttl("px").value, "100");
    ASSERT_EQ(executeCommand(ctx, {"SET", "exat", "v", "EXAT", std::to_string(now / 1000 + 100)}),
              "+OK\r\n");
    int exat = std::stoi(s.ttl("exat").value);      // whole seconds, so 99 or 100
    ASSERT_TRUE(exat >= 99 && exat <= 100);
    ASSERT_EQ(executeCommand(ctx, {"SET", "pxat", "v", "PXAT", std::to_string(now + 100000)}),
              "+OK\r\n");
    ASSERT_EQ(s.ttl("pxat").value, "100");
    ASSERT_EQ(executeCommand(ctx, {"SET", "pxat", "v"}), "+OK\r\n");   // a plain SET clears the TTL
    ASSERT_EQ(s.ttl("pxat").value, "-1");
}

TEST(test_dispatch_set_rejects_bad_options) {
    // Each of these used to reply OK and store the key without a TTL (or,
    // with NX, overwrite it). Errors and their order are Redis's.
    InMemoryStorage s(10);
    CommandContext ctx{s};
    const std::string syntax = "-ERR syntax error\r\n";
    const std::string invalid = "-ERR invalid expire time in 'set' command\r\n";
    const std::string not_int = "-ERR value is not an integer or out of range\r\n";
    ASSERT_EQ(executeCommand(ctx, {"SET", "k", "v", "EX"}), syntax);             // no value
    ASSERT_EQ(executeCommand(ctx, {"SET", "k", "v", "NX"}), syntax);             // not supported
    ASSERT_EQ(executeCommand(ctx, {"SET", "k", "v", "EX", "10", "PX", "100"}), syntax);
    ASSERT_EQ(executeCommand(ctx, {"SET", "k", "v", "EX", "abc", "PX", "1"}), syntax);  // syntax first
    ASSERT_EQ(executeCommand(ctx, {"SET", "k", "v", "EX", "10abc"}), not_int);
    ASSERT_EQ(executeCommand(ctx, {"SET", "k", "v", "EX", "0"}), invalid);
    ASSERT_EQ(executeCommand(ctx, {"SET", "k", "v", "PX", "-5"}), invalid);
    ASSERT_EQ(executeCommand(ctx, {"SET", "k", "v", "PXAT", "0"}), invalid);
    ASSERT_EQ(executeCommand(ctx, {"SET", "k", "v", "EX", "9223372036854775"}), invalid);  // overflows
    ASSERT_FALSE(s.exists("k").success);        // nothing was stored
}

TEST(test_parse_int64_reads_as_redis) {
    // Redis's string2ll: only the canonical form of a number is one
    int64_t v = 42;
    for(const char* ok : {"0", "5", "-5", "10", "9223372036854775807", "-9223372036854775808"}) {
        if(!parseInt64(ok, v) || std::to_string(v) != ok) throw std::runtime_error(std::string("rejected ") + ok);
    }
    for(const char* bad : {"", "-", "05", "-0", "00", "-05", "+5", " 5", "5 ", "5x", "1.5", "--5", "0x10",
                           "9223372036854775808", "-9223372036854775809", "00000000000000000009",
                           "100000000000000000000"}) {
        if(parseInt64(bad, v)) throw std::runtime_error(std::string("accepted '") + bad + "'");
    }
    // A long argument is refused by its length, before any digit is read
    ASSERT_FALSE(parseInt64(std::string(1 << 20, '1'), v));
}

TEST(test_dispatch_strict_integer_arguments) {
    InMemoryStorage s(10);
    CommandContext ctx{s};
    const std::string not_int = "-ERR value is not an integer or out of range\r\n";
    // Non-canonical forms are refused, as Redis 7.0.15 refuses them (from_chars accepted them)
    executeCommand(ctx, {"SET", "k", "v"});
    for(const char* bad : {"010", "-0", "+5", " 5"}) {
        ASSERT_EQ(executeCommand(ctx, {"EXPIRE", "k", bad}), not_int);
        ASSERT_EQ(executeCommand(ctx, {"SET", "k", "v", "EX", bad}), not_int);
    }
    ASSERT_EQ(s.ttl("k").value, "-1");
    ASSERT_EQ(executeCommand(ctx, {"HELLO", "03"}), "-ERR Protocol version is not an integer or out of range\r\n");
    executeCommand(ctx, {"DEL", "k"});
    // SETEX: a TTL of 0 used to store the key without one; std::stoi read "10abc" as 10
    ASSERT_EQ(executeCommand(ctx, {"SETEX", "k", "0", "v"}),
              "-ERR invalid expire time in 'setex' command\r\n");
    ASSERT_EQ(executeCommand(ctx, {"SETEX", "k", "10abc", "v"}), not_int);
    ASSERT_FALSE(s.exists("k").success);
    ASSERT_EQ(executeCommand(ctx, {"SETEX", "k", "100", "v"}), "+OK\r\n");
    ASSERT_EQ(s.ttl("k").value, "100");

    ASSERT_EQ(executeCommand(ctx, {"EXPIRE", "k", "10abc"}), not_int);
    ASSERT_EQ(s.ttl("k").value, "100");
    ASSERT_EQ(executeCommand(ctx, {"EXPIRE", "k", "9223372036854775807"}),
              "-ERR invalid expire time in 'expire' command\r\n");
    ASSERT_EQ(executeCommand(ctx, {"EXPIRE", "k", "3000000000"}), ":1\r\n");    // over INT_MAX
    ASSERT_EQ(executeCommand(ctx, {"EXPIRE", "k", "-1"}), ":1\r\n");   // in the past: gone at once
    ASSERT_FALSE(s.exists("k").success);

    executeCommand(ctx, {"RPUSH", "l", "a", "b"});
    ASSERT_EQ(executeCommand(ctx, {"LRANGE", "l", "0", "1x"}), not_int);
    ASSERT_EQ(executeCommand(ctx, {"LRANGE", "l", "01", "1"}), not_int);
    ASSERT_EQ(executeCommand(ctx, {"LRANGE", "l", "0", "99999999999"}),     // past INT_MAX
              "*2\r\n$1\r\na\r\n$1\r\nb\r\n");
}

TEST(test_dispatch_extreme_expiry_times) {
    // Clients choose these numbers. Converting them to the monotonic clock
    // saturates instead of overflowing (undefined behaviour, which UBSan
    // reports), and TTL can be far more than INT_MAX seconds.
    InMemoryStorage s(10);
    CommandContext ctx{s};
    ASSERT_EQ(executeCommand(ctx, {"SET", "far", "v", "PXAT", "9223372036854775807"}), "+OK\r\n");
    std::string ttl = executeCommand(ctx, {"TTL", "far"});
    ASSERT_EQ(ttl[0], ':');
    ASSERT_TRUE(std::stoll(ttl.substr(1)) > 9000000000000000LL);
    ASSERT_EQ(executeCommand(ctx, {"SET", "past", "v", "PXAT", "1"}), "+OK\r\n");
    ASSERT_FALSE(s.get("past").success);
    ASSERT_EQ(s.dumpState().size(), (size_t)1);     // converts "far" back to Unix time

    const std::string not_int = "-ERR value is not an integer or out of range\r\n";
    executeCommand(ctx, {"SET", "k", "v"});
    ASSERT_EQ(executeCommand(ctx, {"PEXPIREAT", "k", "9223372036854775807"}), ":1\r\n");
    ASSERT_EQ(executeCommand(ctx, {"PEXPIREAT", "k", "10abc"}), not_int);
    ASSERT_EQ(executeCommand(ctx, {"PEXPIREAT", "k", "9223372036854775808"}), not_int);  // overflows
    ASSERT_EQ(executeCommand(ctx, {"PEXPIREAT", "k", "-9223372036854775808"}), ":1\r\n");
    ASSERT_FALSE(s.exists("k").success);    // expired, and no overflow on the way
}

TEST(test_dispatch_write_flags) {
    // Replay runs only commands flagged as writes, so the flags decide what an AOF
    // can contain: every command that changes data needs one, no read may have one
    for(const char* name : {"SET", "SETEX", "DEL", "EXPIRE", "PEXPIREAT", "LPUSH", "RPUSH",
                            "LPOP", "RPOP", "SADD", "SREM", "HSET", "HDEL",
                            "INCR", "DECR", "INCRBY", "DECRBY"}) {
        ASSERT_TRUE(lookupCommand(name) && (lookupCommand(name)->flags & kCmdWrite));
        ASSERT_FALSE(lookupCommand(name)->flags & kCmdNoAuth);
    }
    for(const char* name : {"GET", "EXISTS", "TYPE", "TTL", "LRANGE", "LLEN", "SMEMBERS",
                            "SISMEMBER", "SCARD", "HGET", "HGETALL", "HLEN", "PING", "INFO",
                            "BGREWRITEAOF", "AUTH", "QUIT"}) {
        ASSERT_TRUE(lookupCommand(name) && !(lookupCommand(name)->flags & kCmdWrite));
    }
    // Only these run without the password; a data command flagged by mistake
    // would be open to anyone who can connect
    for(const char* name : {"GET", "EXISTS", "TYPE", "TTL", "LRANGE", "LLEN", "SMEMBERS",
                            "SISMEMBER", "SCARD", "HGET", "HGETALL", "HLEN", "PING", "INFO",
                            "BGREWRITEAOF", "COMMAND", "CLIENT", "CONFIG"}) {
        ASSERT_FALSE(lookupCommand(name)->flags & kCmdNoAuth);
    }
    ASSERT_TRUE(lookupCommand("AUTH")->flags & kCmdNoAuth);
    ASSERT_TRUE(lookupCommand("HELLO")->flags & kCmdNoAuth);   // it can carry the AUTH
    ASSERT_TRUE(lookupCommand("QUIT")->flags & kCmdNoAuth);
}

// ==================== Authentication ====================

const std::string kNoAuth = "-NOAUTH Authentication required.\r\n";
const std::string kWrongPass = "-WRONGPASS invalid username-password pair or user is disabled.\r\n";

TEST(test_constant_time_equals) {
    ASSERT_TRUE(constantTimeEquals("s3cret", "s3cret"));
    ASSERT_FALSE(constantTimeEquals("x3cret", "s3cret"));    // first byte differs
    ASSERT_FALSE(constantTimeEquals("s3cres", "s3cret"));    // last byte differs
    ASSERT_FALSE(constantTimeEquals("s3cre", "s3cret"));     // a prefix
    ASSERT_FALSE(constantTimeEquals("s3cret!", "s3cret"));   // longer
    ASSERT_FALSE(constantTimeEquals("", "s3cret"));
    // Zero padding can't make different lengths equal
    ASSERT_FALSE(constantTimeEquals(std::string("s3cret\0", 7), "s3cret"));
    const std::string longest(kMaxPasswordLength, 'p');
    ASSERT_TRUE(constantTimeEquals(longest, longest));
    ASSERT_FALSE(constantTimeEquals(longest + "p", longest));
    std::string last_differs = longest;
    last_differs.back() = 'q';
    ASSERT_FALSE(constantTimeEquals(last_differs, longest));
    // Every byte value counts, including those above 0x7f
    ASSERT_FALSE(constantTimeEquals("\xff", "\x7f"));
}

TEST(test_auth_required_before_commands) {
    InMemoryStorage s(10);
    const std::string password = "s3cret";
    CommandContext ctx{s};
    ctx.password = &password;
    ctx.authenticated = false;
    ASSERT_EQ(executeCommand(ctx, {"PING"}), kNoAuth);
    ASSERT_EQ(executeCommand(ctx, {"SET", "k", "v"}), kNoAuth);
    ASSERT_FALSE(s.exists("k").success);                 // nothing ran
    ASSERT_EQ(executeCommand(ctx, {"CONFIG", "GET", "x"}), kNoAuth);
    // As in Redis, unknown commands and wrong arities are reported first
    ASSERT_EQ(executeCommand(ctx, {"NOPE"}), "-ERR unknown command 'NOPE', with args beginning with: \r\n");
    ASSERT_EQ(executeCommand(ctx, {"GET"}), "-ERR wrong number of arguments for 'get' command\r\n");
    ASSERT_EQ(executeCommand(ctx, {"AUTH"}), "-ERR wrong number of arguments for 'auth' command\r\n");

    // Wrong passwords and users, Redis's replies word for word
    ASSERT_EQ(executeCommand(ctx, {"AUTH", "wrong"}), kWrongPass);
    ASSERT_EQ(executeCommand(ctx, {"AUTH", "s3cre"}), kWrongPass);
    ASSERT_EQ(executeCommand(ctx, {"AUTH", "s3cret!"}), kWrongPass);
    ASSERT_EQ(executeCommand(ctx, {"AUTH", "nobody", "s3cret"}), kWrongPass);
    ASSERT_EQ(executeCommand(ctx, {"AUTH", "DEFAULT", "s3cret"}), kWrongPass);   // case-sensitive
    ASSERT_EQ(executeCommand(ctx, {"AUTH", "default", "s3cret", "x"}), "-ERR syntax error\r\n");
    ASSERT_FALSE(ctx.authenticated);

    ASSERT_EQ(executeCommand(ctx, {"auth", "s3cret"}), "+OK\r\n");
    ASSERT_TRUE(ctx.authenticated);
    ASSERT_EQ(executeCommand(ctx, {"SET", "k", "v"}), "+OK\r\n");
    // A failed AUTH afterwards changes nothing, as in Redis
    ASSERT_EQ(executeCommand(ctx, {"AUTH", "wrong"}), kWrongPass);
    ASSERT_EQ(executeCommand(ctx, {"GET", "k"}), "$1\r\nv\r\n");

    // The form with a user name
    ctx.authenticated = false;
    ASSERT_EQ(executeCommand(ctx, {"AUTH", "default", "s3cret"}), "+OK\r\n");
    ASSERT_TRUE(ctx.authenticated);
}

TEST(test_quit_needs_no_auth) {
    InMemoryStorage s(10);
    const std::string password = "s3cret";
    CommandContext ctx{s};
    ctx.password = &password;
    ctx.authenticated = false;
    ASSERT_EQ(executeCommand(ctx, {"QUIT"}), "+OK\r\n");
    ASSERT_TRUE(ctx.close_connection);
}

TEST(test_auth_without_a_password) {
    // No password: every client is authenticated, and AUTH answers as Redis does
    InMemoryStorage s(10);
    CommandContext ctx{s};
    ASSERT_EQ(executeCommand(ctx, {"AUTH", "x"}),
              "-ERR AUTH <password> called without any password configured for the default "
              "user. Are you sure your configuration is correct?\r\n");
    ASSERT_EQ(executeCommand(ctx, {"AUTH", "default", "anything"}), "+OK\r\n");
    ASSERT_EQ(executeCommand(ctx, {"AUTH", "nobody", "x"}), kWrongPass);
    ASSERT_EQ(executeCommand(ctx, {"PING"}), "+PONG\r\n");
}

// ==================== Transactions ====================
// Expected bytes are Redis 7.0.15's for the same commands

TEST(test_transactions_queue_and_run) {
    InMemoryStorage s(10);
    Transaction tx;
    CommandContext ctx{s};
    ctx.transaction = &tx;
    ASSERT_EQ(executeCommand(ctx, {"MULTI"}), "+OK\r\n");
    ASSERT_EQ(executeCommand(ctx, {"SET", "k", "v"}), "+QUEUED\r\n");
    ASSERT_EQ(executeCommand(ctx, {"GET", "k"}), "+QUEUED\r\n");
    ASSERT_FALSE(s.exists("k").success);                    // nothing ran yet
    ASSERT_EQ(executeCommand(ctx, {"EXEC"}), "*2\r\n+OK\r\n$1\r\nv\r\n");
    ASSERT_EQ(executeCommand(ctx, {"multi"}), "+OK\r\n");
    ASSERT_EQ(executeCommand(ctx, {"exec"}), "*0\r\n");     // empty
    // A command that fails as it runs doesn't stop the others: no rollback
    executeCommand(ctx, {"MULTI"});
    executeCommand(ctx, {"SET", "l", "x"});
    executeCommand(ctx, {"LPUSH", "l", "a"});
    executeCommand(ctx, {"GET", "l"});
    ASSERT_EQ(executeCommand(ctx, {"EXEC"}), "*3\r\n+OK\r\n-WRONGTYPE Operation against a key holding "
                                             "the wrong kind of value\r\n$1\r\nx\r\n");
    // DISCARD drops the queue
    executeCommand(ctx, {"MULTI"});
    executeCommand(ctx, {"SET", "d", "1"});
    ASSERT_EQ(executeCommand(ctx, {"DISCARD"}), "+OK\r\n");
    ASSERT_FALSE(s.exists("d").success);
    ASSERT_EQ(executeCommand(ctx, {"EXEC"}), "-ERR EXEC without MULTI\r\n");
    ASSERT_EQ(executeCommand(ctx, {"DISCARD"}), "-ERR DISCARD without MULTI\r\n");
    // HELLO runs at EXEC, and the replies after it in the same EXEC are RESP3
    executeCommand(ctx, {"MULTI"});
    executeCommand(ctx, {"HELLO", "3"});
    executeCommand(ctx, {"GET", "missing"});
    std::string replies = executeCommand(ctx, {"EXEC"});
    ASSERT_EQ(replies.substr(0, 8), "*2\r\n%7\r\n");
    ASSERT_EQ(replies.substr(replies.size() - 3), "_\r\n");
    // QUIT runs at once, even inside MULTI
    executeCommand(ctx, {"MULTI"});
    ASSERT_EQ(executeCommand(ctx, {"QUIT"}), "+OK\r\n");
    ASSERT_TRUE(ctx.close_connection);
}

TEST(test_transactions_abort) {
    InMemoryStorage s(10);
    Transaction tx;
    CommandContext ctx{s};
    ctx.transaction = &tx;
    const std::string execabort = "-EXECABORT Transaction discarded because of previous errors.\r\n";
    // A command refused while queuing aborts the whole transaction
    executeCommand(ctx, {"MULTI"});
    executeCommand(ctx, {"SET", "k", "v"});
    ASSERT_EQ(executeCommand(ctx, {"NOPE"}), "-ERR unknown command 'NOPE', with args beginning with: \r\n");
    ASSERT_EQ(executeCommand(ctx, {"EXEC"}), execabort);
    ASSERT_FALSE(s.exists("k").success);
    ASSERT_EQ(executeCommand(ctx, {"EXEC"}), "-ERR EXEC without MULTI\r\n");    // and it's gone
    executeCommand(ctx, {"MULTI"});
    executeCommand(ctx, {"GET"});
    ASSERT_EQ(executeCommand(ctx, {"EXEC"}), execabort);
    executeCommand(ctx, {"MULTI"});
    ASSERT_EQ(executeCommand(ctx, {"MULTI", "x"}), "-ERR wrong number of arguments for 'multi' command\r\n");
    ASSERT_EQ(executeCommand(ctx, {"EXEC"}), execabort);
    // Not allowed inside a transaction (in Kosh: a foreground rewrite would split it in the AOF)
    executeCommand(ctx, {"MULTI"});
    ASSERT_EQ(executeCommand(ctx, {"BGREWRITEAOF"}), "-ERR Command not allowed inside a transaction\r\n");
    ASSERT_EQ(executeCommand(ctx, {"EXEC"}), execabort);
    // A nested MULTI is an error, but doesn't abort
    executeCommand(ctx, {"MULTI"});
    ASSERT_EQ(executeCommand(ctx, {"MULTI"}), "-ERR MULTI calls can not be nested\r\n");
    executeCommand(ctx, {"PING"});
    ASSERT_EQ(executeCommand(ctx, {"EXEC"}), "*1\r\n+PONG\r\n");
    // An EXEC refused itself discards, saying why
    executeCommand(ctx, {"MULTI"});
    executeCommand(ctx, {"SET", "k", "v"});
    ASSERT_EQ(executeCommand(ctx, {"EXEC", "x"}),
              "-EXECABORT Transaction discarded because of: ERR wrong number of arguments for 'exec' command\r\n");
    ASSERT_EQ(executeCommand(ctx, {"EXEC"}), "-ERR EXEC without MULTI\r\n");
    ASSERT_FALSE(s.exists("k").success);

    // Before AUTH: MULTI is refused, and EXEC says why
    const std::string password = "s3cret";
    CommandContext locked{s};
    locked.transaction = &tx;
    locked.password = &password;
    locked.authenticated = false;
    ASSERT_EQ(executeCommand(locked, {"MULTI"}), kNoAuth);
    ASSERT_EQ(executeCommand(locked, {"EXEC"}),
              "-EXECABORT Transaction discarded because of: NOAUTH Authentication required.\r\n");
}

TEST(test_transactions_in_the_aof) {
    // A transaction that writes is logged between MULTI and EXEC; one that
    // only reads isn't logged at all
    const std::string aof_file = "test_aof_transactions.aof";
    std::remove(aof_file.c_str());
    {
        AOFLogger aof(aof_file);
        InMemoryStorage s(10, &aof);
        Transaction tx;
        CommandContext ctx{s, &aof};
        ctx.transaction = &tx;
        for(const auto& command : std::vector<std::vector<std::string>>{
                {"MULTI"}, {"SET", "a", "1"}, {"SET", "b", "2"}, {"EXEC"},
                {"MULTI"}, {"GET", "a"}, {"EXEC"}}) {
            executeCommand(ctx, command);
        }
    }
    std::string bytes;
    {
        AOFLogger aof(aof_file);
        bytes = aof.readRaw();
    }
    ASSERT_EQ(bytes, "*1\r\n$5\r\nMULTI\r\n"
                     "*3\r\n$3\r\nSET\r\n$1\r\na\r\n$1\r\n1\r\n*3\r\n$3\r\nSET\r\n$1\r\nb\r\n$1\r\n2\r\n"
                     "*1\r\n$4\r\nEXEC\r\n");
    AOFLogger aof(aof_file);
    InMemoryStorage s(10, &aof);
    auto loaded = replayAOF(s, aof);
    ASSERT_TRUE(loaded.ok);
    ASSERT_EQ(loaded.commands, size_t{2});
    ASSERT_EQ(s.get("a").value, "1");
    ASSERT_EQ(s.get("b").value, "2");
    std::remove(aof_file.c_str());
}

TEST(test_aof_replay_drops_an_incomplete_transaction) {
    // The server stopped while writing a transaction: replay applies none of
    // it, and cuts it off the file, as an incomplete record
    auto record = [](std::initializer_list<std::string_view> words) {
        std::string r;
        RespParser::appendArray(r, words);
        return r;
    };
    const std::string before = record({"SET", "x", "1"});
    const std::string multi = record({"MULTI"});
    const std::string set_a = record({"SET", "a", "1"});
    const std::string set_b = record({"SET", "b", "1"});
    const std::string aof_file = "test_aof_incomplete_tx.aof";
    // Cut after a whole record, and in the middle of one
    for(const std::string& tail : {multi + set_a + set_b, multi + set_a + set_b.substr(0, 9)}) {
        std::remove(aof_file.c_str());
        { std::ofstream(aof_file, std::ios::binary) << before << tail; }
        AOFLogger aof(aof_file);
        InMemoryStorage s(10, &aof);
        auto loaded = replayAOF(s, aof);
        ASSERT_TRUE(loaded.ok);
        ASSERT_EQ(loaded.truncated_bytes, tail.size());
        ASSERT_EQ(s.get("x").value, "1");
        ASSERT_FALSE(s.exists("a").success);
        ASSERT_EQ(aof.readRaw(), before);
    }
    // A transaction's markers out of place mean damage, not a cut-short write
    for(const std::string& bad : {before + record({"EXEC"}), before + multi + multi + record({"EXEC"})}) {
        std::remove(aof_file.c_str());
        { std::ofstream(aof_file, std::ios::binary) << bad; }
        AOFLogger aof(aof_file);
        InMemoryStorage s(10, &aof);
        auto loaded = replayAOF(s, aof);
        ASSERT_FALSE(loaded.ok);
        ASSERT_TRUE(loaded.error.find("damaged") != std::string::npos);
    }
    std::remove(aof_file.c_str());
}

// ==================== Counters and Several Keys (C5) ====================

TEST(test_incr_decr) {
    // Redis 7.0.15's replies (compare_with_redis.py checks them byte for byte)
    InMemoryStorage s(10);
    CommandContext ctx{s};
    const std::string not_int = "-ERR value is not an integer or out of range\r\n";
    const std::string overflow = "-ERR increment or decrement would overflow\r\n";
    ASSERT_EQ(executeCommand(ctx, {"INCR", "c"}), ":1\r\n");            // a missing key counts from 0
    ASSERT_EQ(executeCommand(ctx, {"INCRBY", "c", "41"}), ":42\r\n");
    ASSERT_EQ(executeCommand(ctx, {"DECR", "c"}), ":41\r\n");
    ASSERT_EQ(executeCommand(ctx, {"DECRBY", "c", "-9"}), ":50\r\n");
    ASSERT_EQ(s.get("c").value, "50");
    ASSERT_EQ(s.type("c").value, "string");

    // A value is a number only in its canonical form; anything else is left alone
    for(const char* value : {"abc", "", "05", "-0", "+1", " 1", "1 ", "1.5", "100000000000000000000"}) {
        s.set("v", value);
        ASSERT_EQ(executeCommand(ctx, {"INCR", "v"}), not_int);
        ASSERT_EQ(s.get("v").value, value);
    }
    // So is the increment, which is checked before the key
    s.rpush("l", {"a"});
    for(const char* bad : {"abc", "1.5", "01", "+1", "", "9223372036854775808"}) {
        ASSERT_EQ(executeCommand(ctx, {"INCRBY", "c", bad}), not_int);
        ASSERT_EQ(executeCommand(ctx, {"DECRBY", "l", bad}), not_int);
    }
    ASSERT_EQ(s.get("c").value, "50");
    ASSERT_EQ(executeCommand(ctx, {"INCR", "l"}),
              "-WRONGTYPE Operation against a key holding the wrong kind of value\r\n");

    // The edges of int64_t: a sum that doesn't fit changes nothing
    s.set("m", "9223372036854775806");
    ASSERT_EQ(executeCommand(ctx, {"INCR", "m"}), ":9223372036854775807\r\n");
    ASSERT_EQ(executeCommand(ctx, {"INCR", "m"}), overflow);
    ASSERT_EQ(executeCommand(ctx, {"INCRBY", "m", "-9223372036854775808"}), ":-1\r\n");
    s.set("m", "-9223372036854775807");
    ASSERT_EQ(executeCommand(ctx, {"DECR", "m"}), ":-9223372036854775808\r\n");
    ASSERT_EQ(executeCommand(ctx, {"DECRBY", "m", "1"}), overflow);
    ASSERT_EQ(s.get("m").value, "-9223372036854775808");
    // DECRBY's own check: the negation of the smallest int64_t doesn't fit
    ASSERT_EQ(executeCommand(ctx, {"DECRBY", "n", "-9223372036854775808"}), "-ERR decrement would overflow\r\n");
    ASSERT_FALSE(s.exists("n").success);
    ASSERT_EQ(executeCommand(ctx, {"INCRBY", "n", "-9223372036854775808"}), ":-9223372036854775808\r\n");

    // The value changes in place: the TTL stays. An expired key counts from 0, without one.
    executeCommand(ctx, {"SET", "t", "1", "EX", "100"});
    ASSERT_EQ(executeCommand(ctx, {"INCR", "t"}), ":2\r\n");
    ASSERT_EQ(s.ttl("t").value, "100");
    executeCommand(ctx, {"SET", "e", "7", "PX", "1"});
    std::this_thread::sleep_for(std::chrono::milliseconds(5));
    ASSERT_EQ(executeCommand(ctx, {"INCR", "e"}), ":1\r\n");
    ASSERT_EQ(s.ttl("e").value, "-1");
}

TEST(test_aof_incr_is_logged_as_incrby) {
    // All four are logged as INCRBY with the delta, and a failed one not at
    // all; replay reaches the same values, and keeps the TTL
    const std::string aof_file = "test_aof_incr.aof";
    std::remove(aof_file.c_str());
    {
        AOFLogger aof(aof_file);
        InMemoryStorage s(10, &aof);
        CommandContext ctx{s, &aof};
        for(const auto& command : std::vector<std::vector<std::string>>{
                {"INCR", "c"}, {"DECR", "c"}, {"INCRBY", "c", "10"}, {"DECRBY", "c", "3"},
                {"SET", "t", "5", "EX", "100"}, {"INCR", "t"},
                {"SET", "w", "abc"}, {"INCR", "w"},                         // not an integer
                {"INCRBY", "c", "9223372036854775807"},                    // overflow
                {"DECRBY", "c", "-9223372036854775808"}, {"INCRBY", "c", "x"}}) {
            executeCommand(ctx, command);
        }
    }
    AOFLogger aof(aof_file);
    auto records = aofRecords(aof.readRaw());
    ASSERT_EQ(records.size(), size_t{7});
    using Record = std::vector<std::string>;
    ASSERT_EQ(records[0], (Record{"INCRBY", "c", "1"}));
    ASSERT_EQ(records[1], (Record{"INCRBY", "c", "-1"}));
    ASSERT_EQ(records[2], (Record{"INCRBY", "c", "10"}));
    ASSERT_EQ(records[3], (Record{"INCRBY", "c", "-3"}));
    ASSERT_EQ(records[5], (Record{"INCRBY", "t", "1"}));
    ASSERT_EQ(records[6], (Record{"SET", "w", "abc"}));
    InMemoryStorage s(10, &aof);
    ASSERT_TRUE(replayAOF(s, aof).ok);
    ASSERT_EQ(s.get("c").value, "7");
    ASSERT_EQ(s.get("t").value, "6");
    ASSERT_EQ(s.ttl("t").value, "100");
    ASSERT_EQ(s.get("w").value, "abc");
    std::remove(aof_file.c_str());
}

TEST(test_del_exists_several_keys) {
    InMemoryStorage s(10);
    CommandContext ctx{s};
    s.set("a", "1");
    s.rpush("l", {"x"});
    s.sadd("s", {"m"});
    s.hset("h", {{"f", "v"}});
    ASSERT_EQ(executeCommand(ctx, {"EXISTS", "a", "l", "s", "h", "missing"}), ":4\r\n");
    ASSERT_EQ(executeCommand(ctx, {"EXISTS", "a", "a", "missing", "a"}), ":3\r\n");    // twice counts twice
    ASSERT_EQ(executeCommand(ctx, {"DEL", "a", "a", "missing"}), ":1\r\n");           // but is removed once
    ASSERT_EQ(executeCommand(ctx, {"DEL", "l", "s", "h"}), ":3\r\n");
    ASSERT_EQ(s.stats().keys, size_t{0});
    ASSERT_EQ(executeCommand(ctx, {"DEL"}), "-ERR wrong number of arguments for 'del' command\r\n");
    ASSERT_EQ(executeCommand(ctx, {"EXISTS"}), "-ERR wrong number of arguments for 'exists' command\r\n");

    // An expired key doesn't exist: it isn't counted, and is removed
    s.set("live", "1");
    executeCommand(ctx, {"SET", "gone", "1", "PX", "1"});
    std::this_thread::sleep_for(std::chrono::milliseconds(5));
    ASSERT_EQ(executeCommand(ctx, {"EXISTS", "live", "gone"}), ":1\r\n");
    ASSERT_EQ(s.stats().keys, size_t{1});
    executeCommand(ctx, {"SET", "gone", "1", "PX", "1"});
    std::this_thread::sleep_for(std::chrono::milliseconds(5));
    ASSERT_EQ(executeCommand(ctx, {"DEL", "gone", "live"}), ":1\r\n");
    ASSERT_EQ(s.stats().keys, size_t{0});

    // Each key EXISTS looks at is a keyspace hit or miss, as in Redis; DEL counts neither
    auto before = s.stats();
    s.set("a", "1");
    executeCommand(ctx, {"EXISTS", "a", "b", "a"});
    executeCommand(ctx, {"DEL", "a", "b"});
    ASSERT_EQ(s.stats().keyspace_hits - before.keyspace_hits, uint64_t{2});
    ASSERT_EQ(s.stats().keyspace_misses - before.keyspace_misses, uint64_t{1});
}

TEST(test_aof_del_several_keys_is_one_record) {
    // One record, the command as given (as Redis logs it), so a crash can't
    // leave half a DEL; none when nothing was removed
    const std::string aof_file = "test_aof_del_keys.aof";
    std::remove(aof_file.c_str());
    {
        AOFLogger aof(aof_file);
        InMemoryStorage s(10, &aof);
        CommandContext ctx{s, &aof};
        for(const auto& command : std::vector<std::vector<std::string>>{
                {"SET", "a", "1"}, {"SET", "b", "2"}, {"SET", "c", "3"},
                {"DEL", "a", "missing", "b"}, {"DEL", "x", "y"}, {"DEL", "c"}}) {
            executeCommand(ctx, command);
        }
    }
    AOFLogger aof(aof_file);
    auto records = aofRecords(aof.readRaw());
    using Record = std::vector<std::string>;
    ASSERT_EQ(records.size(), size_t{5});
    ASSERT_EQ(records[3], (Record{"DEL", "a", "missing", "b"}));
    ASSERT_EQ(records[4], (Record{"DEL", "c"}));
    InMemoryStorage s(10, &aof);
    ASSERT_TRUE(replayAOF(s, aof).ok);
    ASSERT_EQ(s.stats().keys, size_t{0});
    std::remove(aof_file.c_str());
}

TEST(test_mget_mset) {
    InMemoryStorage s(10);
    CommandContext ctx{s};
    s.rpush("l", {"x"});
    executeCommand(ctx, {"SET", "t", "old", "EX", "100"});
    ASSERT_EQ(executeCommand(ctx, {"MSET", "a", "1", "b", "", "a", "2", "t", "new"}), "+OK\r\n");
    ASSERT_EQ(s.get("a").value, "2");            // the last value given wins
    ASSERT_EQ(s.ttl("t").value, "-1");           // as SET: the TTL goes
    // A list, or nothing: nil, not WRONGTYPE
    ASSERT_EQ(executeCommand(ctx, {"MGET", "a", "b", "missing", "l", "a"}),
              "*5\r\n$1\r\n2\r\n$0\r\n\r\n$-1\r\n$-1\r\n$1\r\n2\r\n");
    ctx.protocol = 3;
    ASSERT_EQ(executeCommand(ctx, {"MGET", "missing", "a"}), "*2\r\n_\r\n$1\r\n2\r\n");
    ASSERT_EQ(executeCommand(ctx, {"MSET", "l", "v"}), "+OK\r\n");            // over a list
    ASSERT_EQ(s.type("l").value, "string");
    ASSERT_EQ(executeCommand(ctx, {"MSET", "a", "1", "b"}), "-ERR wrong number of arguments for 'mset' command\r\n");
    ASSERT_EQ(s.get("a").value, "2");
    ASSERT_EQ(executeCommand(ctx, {"MGET"}), "-ERR wrong number of arguments for 'mget' command\r\n");

    // Each key MGET reads is a hit or a miss (a hash too, as in Redis); MSET counts neither
    s.hset("h", {{"f", "v"}});
    auto before = s.stats();
    executeCommand(ctx, {"MGET", "a", "nothing", "h"});
    executeCommand(ctx, {"MSET", "z", "1"});
    ASSERT_EQ(s.stats().keyspace_hits - before.keyspace_hits, uint64_t{2});
    ASSERT_EQ(s.stats().keyspace_misses - before.keyspace_misses, uint64_t{1});

    // An expired key is nil, and removed there and then, as GET removes it
    executeCommand(ctx, {"SET", "gone", "1", "PX", "1"});
    std::this_thread::sleep_for(std::chrono::milliseconds(5));
    const auto keys = s.stats().keys;
    ASSERT_EQ(executeCommand(ctx, {"MGET", "gone"}), "*1\r\n_\r\n");
    ASSERT_EQ(s.stats().keys, keys - 1);
}

TEST(test_aof_mset_is_one_record) {
    const std::string aof_file = "test_aof_mset.aof";
    std::remove(aof_file.c_str());
    {
        AOFLogger aof(aof_file);
        InMemoryStorage s(10, &aof);
        CommandContext ctx{s, &aof};
        executeCommand(ctx, {"SET", "a", "0", "EX", "100"});
        executeCommand(ctx, {"MSET", "a", "1", "b", "2", "a", "3"});
        executeCommand(ctx, {"MGET", "a", "b"});            // a read: not logged
        executeCommand(ctx, {"MSET", "a", "1", "b"});        // refused: not logged
    }
    AOFLogger aof(aof_file);
    auto records = aofRecords(aof.readRaw());
    ASSERT_EQ(records.size(), size_t{2});
    ASSERT_EQ(records[1], (std::vector<std::string>{"MSET", "a", "1", "b", "2", "a", "3"}));
    InMemoryStorage s(10, &aof);
    ASSERT_TRUE(replayAOF(s, aof).ok);
    ASSERT_EQ(s.get("a").value, "3");
    ASSERT_EQ(s.ttl("a").value, "-1");
    ASSERT_EQ(s.get("b").value, "2");
    std::remove(aof_file.c_str());
}

TEST(test_mset_evicts_after_its_record) {
    // Capacity 2, SIEVE: x was read, so the hand passes it and evicts a, a key
    // the MSET has just written. Making room before each key logged "DEL a"
    // before the MSET record: replay then read the DEL first (nothing to
    // delete), stored a and b, and evicted x once loaded. A restart held
    // {a, b}; the server had {x, b}. The DELs must follow the record.
    const std::string aof_file = "test_aof_mset_evict.aof";
    using Record = std::vector<std::string>;
    for(EvictionPolicy policy : {EvictionPolicy::SIEVE, EvictionPolicy::LRU}) {
        std::remove(aof_file.c_str());
        {
            AOFLogger aof(aof_file);
            InMemoryStorage s(2, &aof, policy);
            CommandContext ctx{s, &aof};
            s.set("x", "1");
            s.get("x");
            executeCommand(ctx, {"MSET", "a", "1", "b", "2"});
            ASSERT_EQ(s.stats().keys, size_t{2});
            ASSERT_TRUE(s.exists("b").success);
            ASSERT_EQ(s.exists("x").success, policy == EvictionPolicy::SIEVE);   // LRU evicts x, the oldest
        }
        std::vector<std::string> live = policy == EvictionPolicy::SIEVE ? Record{"x", "b"} : Record{"a", "b"};
        AOFLogger aof(aof_file);
        auto records = aofRecords(aof.readRaw());
        ASSERT_EQ(records.size(), size_t{3});
        ASSERT_EQ(records[1][0], "MSET");
        ASSERT_EQ(records[2][0], "DEL");
        InMemoryStorage s(2, &aof, policy);
        ASSERT_TRUE(replayAOF(s, aof).ok);
        ASSERT_EQ(s.stats().keys, size_t{2});
        for(const auto& key : live) ASSERT_TRUE(s.exists(key).success);
    }
    // More new keys than fit: the table goes to the capacity, not past it
    std::remove(aof_file.c_str());
    InMemoryStorage s(2);
    CommandContext ctx{s};
    executeCommand(ctx, {"MSET", "a", "1", "b", "2", "c", "3"});
    ASSERT_EQ(s.stats().keys, size_t{2});
    ASSERT_EQ(s.stats().evicted_keys, uint64_t{1});
}

TEST(test_pttl_pexpire_persist_dbsize) {
    // Redis 7.0.15's replies (compare_with_redis.py checks them byte for byte)
    InMemoryStorage s(10);
    CommandContext ctx{s};
    ASSERT_EQ(executeCommand(ctx, {"PTTL", "k"}), ":-2\r\n");
    s.set("k", "v");
    ASSERT_EQ(executeCommand(ctx, {"PTTL", "k"}), ":-1\r\n");
    // Not a whole number of seconds, so PTTL rounded to seconds (1234000)
    // falls outside the window; TTL rounds to the nearest second
    ASSERT_EQ(executeCommand(ctx, {"PEXPIRE", "k", "1234567"}), ":1\r\n");
    std::string pttl = executeCommand(ctx, {"PTTL", "k"});
    long long ms = std::stoll(pttl.substr(1));
    ASSERT_TRUE(ms > 1234567 - 100 && ms <= 1234567);
    ASSERT_EQ(executeCommand(ctx, {"TTL", "k"}), ":1235\r\n");

    // Bad times change nothing
    ASSERT_EQ(executeCommand(ctx, {"PEXPIRE", "k", "abc"}), "-ERR value is not an integer or out of range\r\n");
    ASSERT_EQ(executeCommand(ctx, {"PEXPIRE", "k", "9223372036854775807"}),
              "-ERR invalid expire time in 'pexpire' command\r\n");
    ASSERT_EQ(executeCommand(ctx, {"PEXPIRE", "missing", "1000"}), ":0\r\n");

    // PERSIST: 1 only when it removed an expiry
    ASSERT_EQ(executeCommand(ctx, {"PERSIST", "k"}), ":1\r\n");
    ASSERT_EQ(executeCommand(ctx, {"PTTL", "k"}), ":-1\r\n");
    ASSERT_EQ(executeCommand(ctx, {"PERSIST", "k"}), ":0\r\n");
    ASSERT_EQ(executeCommand(ctx, {"PERSIST", "missing"}), ":0\r\n");

    // A time already past deletes the key at once, as Redis does, and isn't
    // counted as an expiry (Redis doesn't count it either)
    s.set("a", "1");
    s.set("b", "2");
    ASSERT_EQ(executeCommand(ctx, {"DBSIZE"}), ":3\r\n");
    ASSERT_EQ(executeCommand(ctx, {"PEXPIRE", "a", "0"}), ":1\r\n");
    ASSERT_EQ(executeCommand(ctx, {"EXPIRE", "b", "-5"}), ":1\r\n");
    ASSERT_EQ(s.stats().keys, size_t{1});                       // gone, not just marked
    ASSERT_EQ(executeCommand(ctx, {"DBSIZE"}), ":1\r\n");
    ASSERT_EQ(s.stats().expired_keys, uint64_t{0});

    // A key whose time runs out is still in the table (expiry is lazy) until
    // DBSIZE removes it, counted as an expiry
    s.set("t", "x");
    executeCommand(ctx, {"PEXPIRE", "t", "30"});
    std::this_thread::sleep_for(std::chrono::milliseconds(60));
    ASSERT_EQ(s.stats().keys, size_t{2});
    ASSERT_EQ(executeCommand(ctx, {"DBSIZE"}), ":1\r\n");
    ASSERT_EQ(s.stats().keys, size_t{1});
    ASSERT_EQ(s.stats().expired_keys, uint64_t{1});
}

TEST(test_past_expiry_deletes_at_any_moment) {
    // Often enough that the clock's millisecond changes in the middle of some.
    // Each of those used to keep the key for one more millisecond, log it as
    // PEXPIREAT instead of DEL and count it as an expiry
    InMemoryStorage s(10);
    CommandContext ctx{s};
    size_t kept = 0;
    for(int i = 0; i < 200000; ++i) {
        s.set("k", "v");
        executeCommand(ctx, {"PEXPIRE", "k", "0"});
        kept += s.stats().keys;
    }
    ASSERT_EQ(kept, size_t{0});
    ASSERT_EQ(s.stats().expired_keys, uint64_t{0});
}

TEST(test_aof_persist_and_past_expiry) {
    // PERSIST is logged as PERSIST, a time already past as DEL (what Redis
    // writes), a failed PERSIST not at all; replay reaches the same state
    const std::string aof_file = "test_aof_persist.aof";
    std::remove(aof_file.c_str());
    {
        AOFLogger aof(aof_file);
        InMemoryStorage s(10, &aof);
        CommandContext ctx{s, &aof};
        for(const auto& command : std::vector<std::vector<std::string>>{
                {"SET", "k", "v", "EX", "100"}, {"PERSIST", "k"}, {"PERSIST", "k"},
                {"SET", "a", "1"}, {"PEXPIRE", "a", "0"},
                {"SET", "b", "2"}, {"PEXPIRE", "b", "100000"}, {"PERSIST", "missing"}}) {
            executeCommand(ctx, command);
        }
    }
    AOFLogger aof(aof_file);
    auto records = aofRecords(aof.readRaw());
    using Record = std::vector<std::string>;
    ASSERT_EQ(records.size(), size_t{6});
    ASSERT_EQ(records[0][0], "SET");
    ASSERT_EQ(records[1], (Record{"PERSIST", "k"}));
    ASSERT_EQ(records[2], (Record{"SET", "a", "1"}));
    ASSERT_EQ(records[3], (Record{"DEL", "a"}));
    ASSERT_EQ(records[4], (Record{"SET", "b", "2"}));
    ASSERT_EQ(records[5][0], "PEXPIREAT");
    InMemoryStorage s(10, &aof);
    ASSERT_TRUE(replayAOF(s, aof).ok);
    ASSERT_EQ(s.ttl("k").value, "-1");
    ASSERT_FALSE(s.get("a").success);
    ASSERT_EQ(s.ttl("b").value, "100");
    std::remove(aof_file.c_str());
}

TEST(test_glob_match) {
    // The same pairs compare_with_redis.py sends through SCAN MATCH; Redis
    // 7.0.15 gives the same answers (checked byte for byte there)
    struct Case { std::string pattern, key; bool match; };
    const std::vector<Case> cases = {
        {"h?llo", "hello", true}, {"h?llo", "hllo", false}, {"h*llo", "hllo", true},
        {"h*llo", "heeeello", true}, {"h[ae]llo", "hallo", true}, {"h[ae]llo", "hillo", false},
        {"h[^e]llo", "hallo", true}, {"h[^e]llo", "hello", false}, {"h[a-b]llo", "hbllo", true},
        {"h[b-a]llo", "hbllo", true},                        // a range given backwards is turned round
        {"h\\*llo", "h*llo", true}, {"h\\*llo", "hello", false},
        {"[", "[", false}, {"a[", "a", false}, {"a[^", "ab", true},     // unclosed brackets, as Redis
        {"[\\]]", "]", true}, {"[a-]", "-", false}, {"[a-]", "a", true}, // "a-]" is a range a..]
        {"a*", "a", true}, {"a**", "a", true}, {"*a", "a", true}, {"**", "x", true},
        {"a*b*c", "abc", true}, {"a*b*c", "aXbYc", true}, {"a*b*c", "acb", false},
        {"\\", "\\", true}, {"abc\\", "abc\\", true},
        {"[a-\xff]", "\x80", false},                         // bytes compared as signed chars
        {std::string("a?c"), std::string("a\0c", 3), true},  // NUL is a byte like any other
        {"", "x", false}, {"*x*", "axb", true},
        {"[]a]", "a", false},                                // ']' first closes the class
        {"[!a]", "!", true},                                 // '!' isn't negation, '^' is
        {"*", "", false},                                    // Redis's own quirk (SCAN skips MATCH *)
    };
    for(const auto& c : cases) {
        if(globMatch(c.pattern, c.key) != c.match) {
            std::cout << "pattern '" << c.pattern << "' on '" << c.key << "' ";
            ASSERT_EQ(globMatch(c.pattern, c.key), c.match);
        }
    }
    // Exponential patterns end quickly (skip longer matches, CVE-2022-36021)
    auto start = std::chrono::steady_clock::now();
    ASSERT_FALSE(globMatch("a*a*a*a*a*a*a*a*a*a*a*a*a*a*a*b", std::string(5000, 'a')));
    ASSERT_TRUE(std::chrono::steady_clock::now() - start < std::chrono::seconds(1));
    // Nesting stops at kMaxGlobNesting, as in the Redis 7.0.15 Ubuntu ships
    // (measured: "a*" x 1001 matches 1001 'a's on both, x 1002 doesn't).
    // 100,000 levels would recurse 100,000 frames deep without the limit.
    auto stars = [](int n) {
        std::string p;
        for(int i = 0; i < n; i++) p += "a*";
        return p;
    };
    ASSERT_TRUE(globMatch(stars(1001), std::string(1001, 'a')));
    ASSERT_FALSE(globMatch(stars(1002), std::string(1002, 'a')));
    ASSERT_FALSE(globMatch(stars(100000), std::string(100000, 'a')));
}

TEST(test_scan_command) {
    InMemoryStorage s(1000);
    CommandContext ctx{s};
    // The keys of one SCAN reply: *2 $cursor *n $key...
    auto scanStep = [&](const std::string& cursor, std::vector<std::string> extra, std::set<std::string>& seen) {
        std::vector<std::string> command = {"SCAN", cursor};
        command.insert(command.end(), extra.begin(), extra.end());
        std::string reply = executeCommand(ctx, command);
        ASSERT_TRUE(reply.rfind("*2\r\n$", 0) == 0);
        size_t pos = reply.find("\r\n", 4) + 2;                 // after the cursor's length
        size_t end = reply.find("\r\n", pos);
        std::string next = reply.substr(pos, end - pos);
        pos = end + 2;
        size_t n = std::stoul(reply.substr(pos + 1, reply.find("\r\n", pos) - pos - 1));
        pos = reply.find("\r\n", pos) + 2;
        for(size_t i = 0; i < n; i++) {
            size_t len = std::stoul(reply.substr(pos + 1, reply.find("\r\n", pos) - pos - 1));
            pos = reply.find("\r\n", pos) + 2;
            seen.insert(reply.substr(pos, len));
            pos += len + 2;
        }
        ASSERT_EQ(pos, reply.size());
        return next;
    };
    for(int i = 0; i < 300; i++) s.set("key:" + std::to_string(i), "v");
    s.rpush("list:1", {"a"});
    // A full iteration with COUNT 7 returns every key
    std::set<std::string> seen;
    std::string cursor = "0";
    int calls = 0;
    do {
        cursor = scanStep(cursor, {"COUNT", "7"}, seen);
        ASSERT_TRUE(++calls < 10000);
    } while(cursor != "0");
    ASSERT_EQ(seen.size(), size_t{301});
    ASSERT_TRUE(calls > 1);                                    // it took several calls
    // COUNT is how many keys a call gathers before it stops (Redis steps
    // the table until it has them): at least 7 here, and all 301 in one call
    seen.clear();
    ASSERT_TRUE(scanStep("0", {"COUNT", "7"}, seen) != "0");
    ASSERT_TRUE(seen.size() >= 7);
    seen.clear();
    ASSERT_EQ(scanStep("0", {"COUNT", "1000"}, seen), "0");
    ASSERT_EQ(seen.size(), size_t{301});
    // MATCH and TYPE filter
    seen.clear();
    cursor = "0";
    do { cursor = scanStep(cursor, {"MATCH", "key:1?", "COUNT", "50"}, seen); } while(cursor != "0");
    ASSERT_EQ(seen.size(), size_t{10});                        // key:10 .. key:19
    seen.clear();
    cursor = "0";
    uint64_t hits = s.stats().keyspace_hits;
    do { cursor = scanStep(cursor, {"TYPE", "LIST", "COUNT", "1000"}, seen); } while(cursor != "0");
    ASSERT_EQ(seen, (std::set<std::string>{"list:1"}));
    ASSERT_EQ(s.stats().keyspace_hits - hits, uint64_t{301});  // each type check is a read, as in Redis
    // An expired key isn't returned, and is removed when met, counted as an expiry
    s.set("soon", "v");
    s.expireAt("soon", InMemoryStorage::unixTimeMs() + 30);
    std::this_thread::sleep_for(std::chrono::milliseconds(60));
    seen.clear();
    cursor = "0";
    do { cursor = scanStep(cursor, {"COUNT", "1000"}, seen); } while(cursor != "0");
    ASSERT_EQ(seen.count("soon"), size_t{0});
    ASSERT_EQ(s.stats().keys, size_t{301});
    ASSERT_EQ(s.stats().expired_keys, uint64_t{1});
    // The cursor as Redis reads it
    ASSERT_EQ(executeCommand(ctx, {"SCAN", " 0"}), "-ERR invalid cursor\r\n");
    ASSERT_EQ(executeCommand(ctx, {"SCAN", "18446744073709551616"}), "-ERR invalid cursor\r\n");
    ASSERT_EQ(executeCommand(ctx, {"SCAN", "0", "COUNT", "0"}), "-ERR syntax error\r\n");
}

TEST(test_flushall_flushdb) {
    // Redis 7.0.15's replies; afterwards the engine works as new, eviction
    // included (SIEVE's queue and hand were reset, not left dangling)
    for(auto policy : {EvictionPolicy::SIEVE, EvictionPolicy::LRU}) {
        InMemoryStorage s(5, nullptr, policy);
        CommandContext ctx{s};
        for(int i = 0; i < 5; i++) s.set("k" + std::to_string(i), "v", 100);
        s.rpush("k0", {"x"});
        ASSERT_EQ(executeCommand(ctx, {"FLUSHALL"}), "+OK\r\n");
        ASSERT_EQ(s.stats().keys, size_t{0});
        ASSERT_EQ(s.stats().expires, size_t{0});
        ASSERT_EQ(executeCommand(ctx, {"DBSIZE"}), ":0\r\n");
        ASSERT_EQ(executeCommand(ctx, {"SCAN", "0"}), "*2\r\n$1\r\n0\r\n*0\r\n");
        for(int i = 0; i < 20; i++) s.set("n" + std::to_string(i), "v");   // evicts down to 5
        ASSERT_EQ(s.stats().keys, size_t{5});
        ASSERT_EQ(s.get("n19").value, "v");
        for(const char* option : {"SYNC", "async", "Async"}) {
            ASSERT_EQ(executeCommand(ctx, {"FLUSHDB", option}), "+OK\r\n");
            ASSERT_EQ(s.stats().keys, size_t{0});
            s.set("a", "1");
        }
        ASSERT_EQ(executeCommand(ctx, {"FLUSHALL", "now"}), "-ERR syntax error\r\n");
        ASSERT_EQ(executeCommand(ctx, {"FLUSHALL", "SYNC", "ASYNC"}), "-ERR syntax error\r\n");
        ASSERT_EQ(s.get("a").value, "1");                        // a refused flush changes nothing
    }
}

TEST(test_aof_flushall_replays) {
    // Logged as given, even with nothing to remove (as Redis); replay empties
    // the data at the same point, so only what came after survives
    const std::string aof_file = "test_aof_flushall.aof";
    std::remove(aof_file.c_str());
    {
        AOFLogger aof(aof_file);
        InMemoryStorage s(10, &aof);
        CommandContext ctx{s, &aof};
        for(const auto& command : std::vector<std::vector<std::string>>{
                {"SET", "a", "1"}, {"RPUSH", "l", "x"}, {"FLUSHALL"}, {"FLUSHDB", "ASYNC"},
                {"SET", "b", "2"}, {"FLUSHALL", "bad"}}) {
            executeCommand(ctx, command);
        }
    }
    AOFLogger aof(aof_file);
    auto records = aofRecords(aof.readRaw());
    using Record = std::vector<std::string>;
    ASSERT_EQ(records.size(), size_t{5});
    ASSERT_EQ(records[2], (Record{"FLUSHALL"}));
    ASSERT_EQ(records[3], (Record{"FLUSHDB"}));
    InMemoryStorage s(10, &aof);
    ASSERT_TRUE(replayAOF(s, aof).ok);
    ASSERT_FALSE(s.get("a").success);
    ASSERT_FALSE(s.exists("l").success);
    ASSERT_EQ(s.get("b").value, "2");
    std::remove(aof_file.c_str());
}

// ==================== INFO ====================

TEST(test_storage_counts_as_redis_does) {
    // The same counts Redis 7.0.15 gives for the same commands: a read that
    // finds a live key is a hit (WRONGTYPE too), and writes count neither
    InMemoryStorage s(4);
    s.set("a", "1");                            // writes: not counted
    s.lpush("l", {"x"});
    s.hset("h", {{"f", "v"}});
    s.sadd("s", {"m"});
    s.get("a"); s.exists("a"); s.type("a"); s.ttl("a");           // 4 hits
    s.lrange("l", 0, -1); s.llen("l");                              // 2
    s.hget("h", "f"); s.hget("h", "missing-field"); s.hgetall("h"); s.hlen("h");    // 4
    s.smembers("s"); s.sismember("s", "m"); s.scard("s");           // 3
    s.get("l");                                 // WRONGTYPE: still a hit
    for(const char* key : {"x1", "x2"}) {       // every read path's miss
        s.get(key); s.exists(key); s.type(key); s.ttl(key); s.lrange(key, 0, -1); s.llen(key);
        s.hget(key, "f"); s.hgetall(key); s.hlen(key); s.smembers(key); s.sismember(key, "m"); s.scard(key);
    }
    s.lpop("l"); s.del("missing");              // writes again
    auto st = s.stats();
    ASSERT_EQ(st.keyspace_hits, uint64_t{14});
    ASSERT_EQ(st.keyspace_misses, uint64_t{24});
    ASSERT_EQ(st.expired_keys, uint64_t{0});
    ASSERT_EQ(st.evicted_keys, uint64_t{0});
    ASSERT_EQ(st.keys, size_t{3});              // a, h, s (the list emptied, so it went)
    ASSERT_EQ(st.max_keys, size_t{4});

    // Expired, found on a read: a miss and an expiry; to make room: an eviction
    s.setExpiringAt("e", "v", InMemoryStorage::unixTimeMs() - 1);
    ASSERT_EQ(s.stats().expires, size_t{1});
    s.get("e");
    st = s.stats();
    ASSERT_EQ(st.keyspace_misses, uint64_t{25});
    ASSERT_EQ(st.expired_keys, uint64_t{1});
    ASSERT_EQ(st.expires, size_t{0});
    s.set("n1", "1");                           // the fourth key fits
    ASSERT_EQ(s.stats().evicted_keys, uint64_t{0});
    s.set("n2", "1");                           // a fifth: one evicted
    ASSERT_EQ(s.stats().evicted_keys, uint64_t{1});
    ASSERT_EQ(s.stats().expired_keys, uint64_t{1});     // an eviction isn't an expiry
}

TEST(test_info_sections_and_command_count) {
    InMemoryStorage s(10);
    ServerStats server;
    server.tcp_port = 6380;
    server.max_clients = 7;
    server.started = std::chrono::steady_clock::now();
    Transaction tx;
    CommandContext ctx{s, nullptr, 2};
    ctx.server = &server;
    ctx.transaction = &tx;

    std::string all = executeCommand(ctx, {"INFO"});
    ASSERT_TRUE(all.find(std::string("# Server\r\nkosh_version:") + kKoshVersion + "\r\n") != std::string::npos);
    for(const char* line : {"tcp_port:6380\r\n", "connected_clients:2\r\n",
                            "maxclients:7\r\n", "maxkeys:10\r\n", "aof_enabled:0\r\n",
                            "total_commands_processed:0\r\n", "keyspace_hits:0\r\n", "# Keyspace\r\n"}) {
        ASSERT_TRUE(all.find(line) != std::string::npos);
    }
    ASSERT_TRUE(all.find("db0:") == std::string::npos);     // no keys, no db0 line
    ASSERT_TRUE(all.find("redis_version") == std::string::npos);
    // Sections by name, in any case; unknown ones give nothing, as in Redis
    std::string stats = executeCommand(ctx, {"INFO", "STATS"});
    ASSERT_TRUE(stats.find("# Stats\r\n") != std::string::npos);
    ASSERT_TRUE(stats.find("# Server") == std::string::npos);
    std::string two = executeCommand(ctx, {"info", "server", "keyspace"});
    ASSERT_TRUE(two.find("# Server") != std::string::npos && two.find("# Keyspace") != std::string::npos);
    ASSERT_TRUE(two.find("# Clients") == std::string::npos);
    ASSERT_EQ(executeCommand(ctx, {"INFO", "nosuch"}), "$0\r\n\r\n");
    ASSERT_TRUE(executeCommand(ctx, {"INFO", "everything"}).find("# Memory") != std::string::npos);
    // The threads' own numbers come only when asked for, not in a plain INFO
    server.clients = 2;
    for(const char* name : {"threads", "ALL", "everything"}) {
        const std::string line = "# Threads\r\nthread0:commands=" + std::to_string(server.commands_processed) +
                                 ",forwarded_out=0,ran_for_others=0,batches_out=0,batches_in=0,clients=2,keys=0\r\n";
        ASSERT_TRUE(executeCommand(ctx, {"INFO", name}).find(line) != std::string::npos);
    }
    ASSERT_TRUE(all.find("# Threads") == std::string::npos);
    ASSERT_TRUE(executeCommand(ctx, {"INFO", "default"}).find("# Threads") == std::string::npos);
    executeCommand(ctx, {"SET", "k", "v"});
    ASSERT_TRUE(executeCommand(ctx, {"INFO", "keyspace"}).find("db0:keys=1,expires=0\r\n") != std::string::npos);

    // Commands are counted once they have run: EXEC and what it runs, not
    // refused or queued ones
    uint64_t before = server.commands_processed;
    executeCommand(ctx, {"NOPE"});
    executeCommand(ctx, {"GET"});
    executeCommand(ctx, {"MULTI"});
    executeCommand(ctx, {"PING"});
    executeCommand(ctx, {"PING"});
    executeCommand(ctx, {"EXEC"});
    ASSERT_EQ(server.commands_processed - before, uint64_t{4});     // MULTI, EXEC, 2 PINGs
}

// ==================== RESP3 and HELLO ====================
// Expected bytes are Redis 7.0.15's for the same commands

TEST(test_resp3_reply_types) {
    // The replies whose type depends on the protocol, in both
    for(int protocol : {2, 3}) {
        InMemoryStorage s(10);
        CommandContext ctx{s};
        ctx.protocol = protocol;
        bool v3 = protocol == 3;
        const std::string null = v3 ? "_\r\n" : "$-1\r\n";
        ASSERT_EQ(executeCommand(ctx, {"GET", "missing"}), null);
        ASSERT_EQ(executeCommand(ctx, {"LPOP", "missing"}), null);
        ASSERT_EQ(executeCommand(ctx, {"HGET", "missing", "f"}), null);
        executeCommand(ctx, {"HSET", "h", "f", "1"});
        ASSERT_EQ(executeCommand(ctx, {"HGETALL", "h"}),
                  std::string(v3 ? "%1" : "*2") + "\r\n$1\r\nf\r\n$1\r\n1\r\n");
        ASSERT_EQ(executeCommand(ctx, {"HGETALL", "missing"}), v3 ? "%0\r\n" : "*0\r\n");
        executeCommand(ctx, {"SADD", "s", "a"});
        ASSERT_EQ(executeCommand(ctx, {"SMEMBERS", "s"}), std::string(v3 ? "~1" : "*1") + "\r\n$1\r\na\r\n");
        ASSERT_EQ(executeCommand(ctx, {"SMEMBERS", "missing"}), v3 ? "~0\r\n" : "*0\r\n");
        ASSERT_EQ(executeCommand(ctx, {"CONFIG", "GET", "save"}), v3 ? "%0\r\n" : "*0\r\n");
        // Lists stay arrays, and INFO is a verbatim string: "=", length, "txt:"
        executeCommand(ctx, {"RPUSH", "l", "a"});
        ASSERT_EQ(executeCommand(ctx, {"LRANGE", "l", "0", "-1"}), "*1\r\n$1\r\na\r\n");
        std::string info = executeCommand(ctx, {"INFO"});
        ASSERT_EQ(info.substr(0, 1), v3 ? "=" : "$");
        ASSERT_EQ(info.find("txt:# Server") != std::string::npos, v3);
    }
}

TEST(test_hello) {
    InMemoryStorage s(10);
    CommandContext ctx{s};
    ctx.client_id = 7;
    const std::string version = kKoshVersion;   // from Version.h, so a release doesn't edit tests
    const std::string fields = "$6\r\nserver\r\n$4\r\nkosh\r\n$7\r\nversion\r\n$" + std::to_string(version.size()) +
                               "\r\n" + version + "\r\n$5\r\nproto\r\n";
    const std::string rest = "$2\r\nid\r\n:7\r\n$4\r\nmode\r\n$10\r\nstandalone\r\n"
                             "$4\r\nrole\r\n$6\r\nmaster\r\n$7\r\nmodules\r\n*0\r\n";
    // HELLO 3 switches to RESP3 and answers with a map; HELLO 2 back, with an array
    ASSERT_EQ(executeCommand(ctx, {"HELLO", "3"}), "%7\r\n" + fields + ":3\r\n" + rest);
    ASSERT_EQ(ctx.protocol, 3);
    ASSERT_EQ(executeCommand(ctx, {"GET", "missing"}), "_\r\n");
    ASSERT_EQ(executeCommand(ctx, {"HELLO"}), "%7\r\n" + fields + ":3\r\n" + rest);   // no version: keeps it
    ASSERT_EQ(executeCommand(ctx, {"hello", "2"}), "*14\r\n" + fields + ":2\r\n" + rest);
    ASSERT_EQ(ctx.protocol, 2);

    // Errors, Redis's words; none switches the protocol
    ASSERT_EQ(executeCommand(ctx, {"HELLO", "4"}), "-NOPROTO unsupported protocol version\r\n");
    ASSERT_EQ(executeCommand(ctx, {"HELLO", "1"}), "-NOPROTO unsupported protocol version\r\n");
    ASSERT_EQ(executeCommand(ctx, {"HELLO", "x"}), "-ERR Protocol version is not an integer or out of range\r\n");
    ASSERT_EQ(executeCommand(ctx, {"HELLO", "3abc"}), "-ERR Protocol version is not an integer or out of range\r\n");
    ASSERT_EQ(executeCommand(ctx, {"HELLO", "3", "BOGUS"}), "-ERR Syntax error in HELLO option 'BOGUS'\r\n");
    ASSERT_EQ(executeCommand(ctx, {"HELLO", "3", "AUTH", "default"}), "-ERR Syntax error in HELLO option 'AUTH'\r\n");
    ASSERT_EQ(ctx.protocol, 2);

    // No password set: HELLO AUTH works for "default" with any password
    ASSERT_EQ(executeCommand(ctx, {"HELLO", "3", "AUTH", "nobody", "x"}), kWrongPass);
    ASSERT_EQ(ctx.protocol, 2);
    ASSERT_EQ(executeCommand(ctx, {"HELLO", "3", "AUTH", "default", "x"}).substr(0, 4), "%7\r\n");
}

TEST(test_hello_with_a_password) {
    InMemoryStorage s(10);
    const std::string password = "s3cret";
    CommandContext ctx{s};
    ctx.password = &password;
    ctx.authenticated = false;
    const std::string noauth = "-NOAUTH HELLO must be called with the client already authenticated, "
        "otherwise the HELLO AUTH <user> <pass> option can be used to authenticate the client and "
        "select the RESP protocol version at the same time\r\n";
    ASSERT_EQ(executeCommand(ctx, {"HELLO", "3"}), noauth);
    ASSERT_EQ(executeCommand(ctx, {"HELLO"}), noauth);
    ASSERT_EQ(executeCommand(ctx, {"HELLO", "3", "AUTH", "default", "wrong"}), kWrongPass);
    ASSERT_EQ(executeCommand(ctx, {"HELLO", "3", "AUTH", "DEFAULT", "s3cret"}), kWrongPass);
    ASSERT_FALSE(ctx.authenticated);
    ASSERT_EQ(ctx.protocol, 2);
    ASSERT_EQ(executeCommand(ctx, {"PING"}), kNoAuth);
    // What redis-py and node-redis send first when given a password
    ASSERT_EQ(executeCommand(ctx, {"HELLO", "3", "AUTH", "default", "s3cret"}).substr(0, 4), "%7\r\n");
    ASSERT_TRUE(ctx.authenticated);
    ASSERT_EQ(ctx.protocol, 3);
    ASSERT_EQ(executeCommand(ctx, {"GET", "missing"}), "_\r\n");
}

TEST(test_client_subcommands) {
    InMemoryStorage s(10);
    std::string name;
    CommandContext ctx{s};
    ctx.client_id = 42;
    ctx.client_name = &name;
    ASSERT_EQ(executeCommand(ctx, {"CLIENT", "ID"}), ":42\r\n");
    ASSERT_EQ(executeCommand(ctx, {"CLIENT", "GETNAME"}), "$-1\r\n");
    ASSERT_EQ(executeCommand(ctx, {"CLIENT", "SETNAME", "app"}), "+OK\r\n");
    ASSERT_EQ(executeCommand(ctx, {"client", "getname"}), "$3\r\napp\r\n");
    ASSERT_EQ(executeCommand(ctx, {"CLIENT", "SETNAME", "a b"}),
              "-ERR Client names cannot contain spaces, newlines or special characters.\r\n");
    ASSERT_EQ(name, "app");                                         // unchanged
    ASSERT_EQ(executeCommand(ctx, {"CLIENT", "SETNAME", ""}), "+OK\r\n");   // clears it
    ASSERT_EQ(executeCommand(ctx, {"CLIENT", "GETNAME"}), "$-1\r\n");
    ctx.protocol = 3;
    ASSERT_EQ(executeCommand(ctx, {"CLIENT", "GETNAME"}), "_\r\n");
    ASSERT_EQ(executeCommand(ctx, {"HELLO", "3", "SETNAME", "n"}).substr(0, 4), "%7\r\n");
    ASSERT_EQ(name, "n");

    // What clients send on connect and newer Redis versions support: an error
    // they skip, never an OK claiming support Kosh lacks
    ASSERT_EQ(executeCommand(ctx, {"CLIENT", "SETINFO", "LIB-NAME", "redis-py"}),
              "-ERR unknown subcommand 'SETINFO'. Try CLIENT HELP.\r\n");
    ASSERT_EQ(executeCommand(ctx, {"CLIENT", "SETNAME"}),
              "-ERR wrong number of arguments for 'client|setname' command\r\n");
    ASSERT_EQ(executeCommand(ctx, {"CLIENT", "ID", "x"}),
              "-ERR wrong number of arguments for 'client|id' command\r\n");
    ASSERT_EQ(executeCommand(ctx, {"CLIENT"}), "-ERR wrong number of arguments for 'client' command\r\n");
    ASSERT_EQ(executeCommand(ctx, {"CLIENT", "HELP"}).substr(0, 4), "*9\r\n");
}

// ==================== Pollers ====================

#ifndef _WIN32
// The same checks for every poller: the event loop relies on each behaving
// alike, level-triggered (a ready socket is reported until it is drained)
void checkPoller(Poller& poller) {
    int fds[2];
    ASSERT_TRUE(socketpair(AF_UNIX, SOCK_STREAM, 0, fds) == 0);
    std::vector<Poller::Event> ready;
    poller.add(fds[0]);
    ASSERT_EQ(poller.wait(0, ready), 0);            // nothing to read; writing wasn't asked about

    ASSERT_TRUE(write(fds[1], "x", 1) == 1);
    ASSERT_EQ(poller.wait(100, ready), 1);
    ASSERT_TRUE(ready[0].fd == fds[0] && ready[0].readable && !ready[0].writable);
    ASSERT_EQ(poller.wait(0, ready), 1);            // level-triggered: still there until read
    char c;
    ASSERT_TRUE(read(fds[0], &c, 1) == 1);
    ASSERT_EQ(poller.wait(0, ready), 0);

    poller.setInterest(fds[0], false, true);        // only "can it take more data?"
    ASSERT_EQ(poller.wait(100, ready), 1);
    ASSERT_TRUE(ready[0].writable && !ready[0].readable);
    poller.setInterest(fds[0], true, false);

    close(fds[1]);                                  // the peer hangs up: end of stream
    ASSERT_EQ(poller.wait(100, ready), 1);
    ASSERT_TRUE(ready[0].readable);                 // the next recv() returns 0

    poller.remove(fds[0]);
    ASSERT_EQ(poller.wait(0, ready), 0);
    close(fds[0]);
}
#endif

TEST(test_poller_select) {
#ifndef _WIN32
    SelectPoller poller;
    ASSERT_TRUE(poller.canWatch(FD_SETSIZE - 1) && !poller.canWatch(FD_SETSIZE));
    checkPoller(poller);
#endif
}

TEST(test_poller_epoll) {
#ifdef __linux__
    EpollPoller poller;
    ASSERT_TRUE(poller.isOpen());
    ASSERT_TRUE(poller.canWatch(FD_SETSIZE));       // any socket number
    checkPoller(poller);
    ASSERT_TRUE(makePoller("epoll") != nullptr);
#else
    ASSERT_TRUE(makePoller("epoll") == nullptr);    // only on Linux
#endif
    ASSERT_TRUE(makePoller("select") != nullptr);
    ASSERT_TRUE(makePoller("kqueue") == nullptr);
}

// ==================== RESP Parser ====================

using ParseStatus = RespParser::ParseStatus;

// The reason the parser gives for rejecting `input`; fails the test if it doesn't.
std::string protocolErrorOf(const std::string& input, bool authenticated = true) {
    auto parsed = RespParser::parse(input, authenticated);
    if(parsed.status != ParseStatus::Error) {
        throw std::runtime_error("expected a protocol error for: " + input.substr(0, 40));
    }
    return parsed.error;
}

TEST(test_resp_parse_array) {
    // *3\r\n$3\r\nSET\r\n$4\r\nname\r\n$6\r\nmadhav\r\n
    std::string input = "*3\r\n$3\r\nSET\r\n$4\r\nname\r\n$6\r\nmadhav\r\n";
    auto parsed = RespParser::parse(input);
    ASSERT_TRUE(parsed.status == ParseStatus::Ok);
    ASSERT_EQ(parsed.args.size(), (size_t)3);
    ASSERT_EQ(parsed.args[0], "SET");
    ASSERT_EQ(parsed.args[1], "name");
    ASSERT_EQ(parsed.args[2], "madhav");
    ASSERT_EQ(parsed.consumed, input.size());
}

TEST(test_resp_parse_inline) {
    std::string input = "PING\r\n";
    auto parsed = RespParser::parse(input);
    ASSERT_TRUE(parsed.status == ParseStatus::Ok);
    ASSERT_EQ(parsed.args.size(), (size_t)1);
    ASSERT_EQ(parsed.args[0], "PING");
    ASSERT_EQ(parsed.consumed, input.size());
}

TEST(test_resp_parse_incomplete) {
    // Half a RESP command: valid so far, so wait for more data
    std::string input = "*3\r\n$3\r\nSET\r\n$4\r\n";
    auto parsed = RespParser::parse(input);
    ASSERT_TRUE(parsed.status == ParseStatus::NeedMore);
    ASSERT_EQ(parsed.consumed, (size_t)0);
    ASSERT_TRUE(parsed.args.empty());
}

TEST(test_resp_parse_into_reuses_argument_strings) {
    // The server parses every command into the same strings, so parsing
    // allocates nothing once they are large enough. A 16-byte key is too long
    // for the small-string buffer: the same heap buffer must be reused.
    std::vector<std::string> args;
    auto first = RespParser::parseInto(RespParser::array({"SET", "key:000000000001", "v"}), args);
    ASSERT_TRUE(first.status == RespParser::ParseStatus::Ok);
    ASSERT_EQ(first.argc, (size_t)3);
    const char* key_buffer = args[1].data();
    auto second = RespParser::parseInto(RespParser::array({"SET", "key:000000000002", "w"}), args);
    ASSERT_EQ(second.argc, (size_t)3);
    ASSERT_EQ(args[1], "key:000000000002");
    ASSERT_EQ(args[2], "w");
    ASSERT_TRUE(args[1].data() == key_buffer);          // no new allocation

    // A shorter command: argc says how many are its own; the rest are kept
    auto get = RespParser::parseInto(RespParser::array({"GET", "k"}), args);
    ASSERT_EQ(get.argc, (size_t)2);
    ASSERT_EQ(args[0], "GET");
    ASSERT_EQ(args[1], "k");
    ASSERT_EQ(args.size(), (size_t)3);

    // Inline commands go into the same strings
    auto inline_cmd = RespParser::parseInto("RPUSH list a b c\r\n", args);
    ASSERT_EQ(inline_cmd.argc, (size_t)5);
    ASSERT_EQ(args[4], "c");
    ASSERT_EQ(inline_cmd.consumed, (size_t)18);
}

TEST(test_resp_parse_multiple_commands) {
    // Two commands in one buffer (common with TCP pipelining)
    std::string input = "*1\r\n$4\r\nPING\r\n*2\r\n$3\r\nGET\r\n$4\r\nname\r\n";
    auto first = RespParser::parse(input);
    ASSERT_TRUE(first.status == ParseStatus::Ok);
    ASSERT_EQ(first.args[0], "PING");

    auto second = RespParser::parse(std::string_view(input).substr(first.consumed));
    ASSERT_TRUE(second.status == ParseStatus::Ok);
    ASSERT_EQ(second.args[0], "GET");
    ASSERT_EQ(second.args[1], "name");
    ASSERT_EQ(first.consumed + second.consumed, input.size());
}

TEST(test_resp_empty_array_is_skipped) {
    // "*0" and "*-1" carry no command; they are consumed and ignored, as in Redis
    auto parsed = RespParser::parse("*0\r\n");
    ASSERT_TRUE(parsed.status == ParseStatus::Ok);
    ASSERT_TRUE(parsed.args.empty());
    ASSERT_EQ(parsed.consumed, (size_t)4);
    ASSERT_EQ(RespParser::parse("*-1\r\n").consumed, (size_t)5);
}

TEST(test_resp_rejects_malformed_input) {
    // These used to look "incomplete", so the server waited forever,
    // or (std::stoi reading "3abc" as 3) were accepted.
    ASSERT_EQ(protocolErrorOf("*abc\r\n"), "invalid multibulk length");
    ASSERT_EQ(protocolErrorOf("*3abc\r\n"), "invalid multibulk length");
    ASSERT_EQ(protocolErrorOf("*1\r\n$-5\r\n"), "invalid bulk length");
    ASSERT_EQ(protocolErrorOf("*1\r\n$3abc\r\nfoo\r\n"), "invalid bulk length");
    ASSERT_EQ(protocolErrorOf("*1\r\n$+3\r\nfoo\r\n"), "invalid bulk length");
    ASSERT_EQ(protocolErrorOf("*1\r\n$\r\n"), "invalid bulk length");
    ASSERT_EQ(protocolErrorOf("*1\r\n:3\r\n"), "expected '$', got ':'");
    ASSERT_EQ(protocolErrorOf("*1\r\n\r\n"), "expected '$', got '\\x0d'");
    ASSERT_EQ(protocolErrorOf("*1\r\n$3\r\nfooXY"), "bulk string not followed by CRLF");
}

TEST(test_resp_rejects_oversized_input) {
    // A huge declared length is refused at once instead of waited for
    ASSERT_EQ(protocolErrorOf("*1\r\n$2000000000\r\n"), "invalid bulk length");
    ASSERT_EQ(protocolErrorOf("*1\r\n$536870913\r\n"), "invalid bulk length");     // 512 MB + 1
    ASSERT_TRUE(RespParser::parse("*1\r\n$536870912\r\n").status == ParseStatus::NeedMore);
    ASSERT_EQ(protocolErrorOf("*" + std::string(40, '9')), "invalid multibulk length");
    ASSERT_EQ(protocolErrorOf("*1\r\n$" + std::string(40, '9')), "invalid bulk length");
    ASSERT_EQ(protocolErrorOf(std::string(100 * 1024, 'a')), "too big inline request");
}

TEST(test_resp_unauthenticated_limits) {
    // Before AUTH: 10 arguments of 16 KB at most, refused as soon as a header
    // asks for more, without waiting for the data
    std::string ten = "*10\r\n";
    for(int i = 0; i < 10; i++) ten += "$1\r\na\r\n";
    ASSERT_TRUE(RespParser::parse(ten, false).status == ParseStatus::Ok);
    ASSERT_EQ(protocolErrorOf("*11\r\n", false), "unauthenticated multibulk length");
    const std::string bulk(RespParser::kMaxUnauthenticatedBulk, 'b');
    auto largest = RespParser::parse("*1\r\n$16384\r\n" + bulk + "\r\n", false);
    ASSERT_TRUE(largest.status == ParseStatus::Ok);
    ASSERT_EQ(largest.args[0], bulk);
    ASSERT_EQ(protocolErrorOf("*1\r\n$16385\r\n", false), "unauthenticated bulk length");
    ASSERT_EQ(protocolErrorOf("*2\r\n$4\r\nAUTH\r\n$100000\r\n", false), "unauthenticated bulk length");
    // After AUTH, the usual limits
    ASSERT_TRUE(RespParser::parse("*11\r\n").status == ParseStatus::NeedMore);
    ASSERT_TRUE(RespParser::parse("*1\r\n$16385\r\n").status == ParseStatus::NeedMore);
    // An inline command is at most 64 KB either way
    const std::string longest(RespParser::kMaxInlineLength, 'a');
    ASSERT_TRUE(RespParser::parse(longest + "\r\n", false).status == ParseStatus::Ok);
}

TEST(test_resp_inline_length_limit) {
    const std::string longest(RespParser::kMaxInlineLength, 'a');
    auto parsed = RespParser::parse(longest + "\r\n");
    ASSERT_TRUE(parsed.status == ParseStatus::Ok);
    ASSERT_EQ(parsed.args.size(), (size_t)1);
    ASSERT_EQ(parsed.consumed, longest.size() + 2);
    ASSERT_TRUE(RespParser::parse(longest).status == ParseStatus::NeedMore);
    ASSERT_TRUE(RespParser::parse(longest + "\r").status == ParseStatus::NeedMore);
    ASSERT_EQ(protocolErrorOf(longest + "a\r\n"), "too big inline request");
    ASSERT_EQ(protocolErrorOf(longest + "ab"), "too big inline request");  // can't end in time
}

// Feeds `stream` to the parser the way the server receives it: append what
// arrived, parse until NeedMore, keep the rest. `cuts` are where reads end.
std::vector<std::vector<std::string>> parseInPieces(const std::string& stream,
                                                    const std::vector<size_t>& cuts) {
    std::vector<std::vector<std::string>> commands;
    std::string buffer;
    size_t fed = 0;
    auto feedUntil = [&](size_t end) {
        buffer.append(stream, fed, end - fed);
        fed = end;
        while(true) {
            auto parsed = RespParser::parse(buffer);
            if(parsed.status == ParseStatus::NeedMore) return;
            if(parsed.status == ParseStatus::Error) {
                throw std::runtime_error("protocol error after a split: " + parsed.error);
            }
            buffer.erase(0, parsed.consumed);
            if(!parsed.args.empty()) commands.push_back(parsed.args);
        }
    };
    for(size_t cut : cuts) feedUntil(cut);
    feedUntil(stream.size());
    if(!buffer.empty()) throw std::runtime_error("bytes left unparsed after a split");
    return commands;
}

TEST(test_resp_every_split_point) {
    // However TCP splits this stream between reads, the commands must be the same.
    // It has arguments containing "\r\n", an empty argument, inline commands with
    // both line endings, a blank line and an empty array.
    const std::string stream =
        "*3\r\n$3\r\nSET\r\n$6\r\nkey\r\n1\r\n$0\r\n\r\n"
        "PING\r\n"
        "\r\n"
        "*0\r\n"
        "*2\r\n$3\r\nGET\r\n$6\r\nkey\r\n1\r\n"
        "ECHO  hello   world\n";
    const std::vector<std::vector<std::string>> expected = {
        {"SET", "key\r\n1", ""}, {"PING"}, {"GET", "key\r\n1"}, {"ECHO", "hello", "world"}};

    ASSERT_TRUE(parseInPieces(stream, {}) == expected);
    for(size_t i = 0; i <= stream.size(); i++) {                // every split into two reads
        ASSERT_TRUE(parseInPieces(stream, {i}) == expected);
        for(size_t j = i; j <= stream.size(); j++) {            // and into three
            ASSERT_TRUE(parseInPieces(stream, {i, j}) == expected);
        }
    }
    std::vector<size_t> everyByte;                              // one byte per read
    for(size_t i = 1; i < stream.size(); i++) everyByte.push_back(i);
    ASSERT_TRUE(parseInPieces(stream, everyByte) == expected);
}

TEST(test_resp_serialize) {
    ASSERT_EQ(RespParser::simpleString("OK"), "+OK\r\n");
    ASSERT_EQ(RespParser::error("ERR bad"), "-ERR bad\r\n");
    ASSERT_EQ(RespParser::error("ERR a\r\nb\nc"), "-ERR a  b c\r\n");   // stays one line
    ASSERT_EQ(RespParser::integer(42), ":42\r\n");
    ASSERT_EQ(RespParser::nullBulk(), "$-1\r\n");
    ASSERT_EQ(RespParser::bulkString("hi"), "$2\r\nhi\r\n");
}

// ==================== Main ======================================

int main() {
    std::cout << "\n========== Kosh Test Suite ==========\n\n";

    std::cout << "[Basic Operations]\n";
    RUN_TEST(test_set_and_get);
    RUN_TEST(test_get_nonexistent_key);
    RUN_TEST(test_overwrite_existing_key);
    RUN_TEST(test_delete_key);
    RUN_TEST(test_delete_nonexistent_key);
    RUN_TEST(test_exists_found);
    RUN_TEST(test_exists_not_found);

    std::cout << "\n[LRU Eviction]\n";
    RUN_TEST(test_lru_eviction_basic);
    RUN_TEST(test_lru_refresh_with_get);
    RUN_TEST(test_exists_does_not_refresh_lru);
    RUN_TEST(test_lru_capacity_one);
    RUN_TEST(test_capacity_zero_is_rejected);
    RUN_TEST(test_table_grows_with_the_keys);
    RUN_TEST(test_huge_capacity_allocates_nothing_up_front);

    std::cout << "\n[Key Table]\n";
    RUN_TEST(test_keytable_basics);
    RUN_TEST(test_keytable_one_long_chain);
    RUN_TEST(test_keytable_matches_unordered_map);
    RUN_TEST(test_keytable_rehash_is_incremental);
    RUN_TEST(test_keytable_scan);
    RUN_TEST(test_keytable_big_table_given_back);
    RUN_TEST(test_siphash24_reference_vectors);
    RUN_TEST(test_siphash13_matches_cpython);
    RUN_TEST(test_keyed_hash_depends_on_the_key);
    RUN_TEST(test_tables_hash_with_their_own_key);

    std::cout << "\n[SIEVE Eviction]\n";
    RUN_TEST(test_sieve_evicts_first_unvisited_key);
    RUN_TEST(test_sieve_differs_from_lru);
    RUN_TEST(test_sieve_hand_moves_off_a_deleted_key);
    RUN_TEST(test_eviction_matches_a_model);
    RUN_TEST(test_load_file_with_a_key_twice);

    std::cout << "\n[TTL Expiration]\n";
    RUN_TEST(test_ttl_expiration);
    RUN_TEST(test_ttl_check_remaining);
    RUN_TEST(test_ttl_no_expiry);
    RUN_TEST(test_expire_existing_key);
    RUN_TEST(test_exists_removes_expired_key);

    std::cout << "\n[TTL > LRU Priority]\n";
    RUN_TEST(test_ttl_evicted_before_lru);
    RUN_TEST(test_expired_keys_evicted_before_live_ones);

    std::cout << "\n[Persistence]\n";
    RUN_TEST(test_save_and_load);
    RUN_TEST(test_load_enforces_capacity);
    RUN_TEST(test_save_skips_expired_keys);
    RUN_TEST(test_load_nonexistent_file);

    std::cout << "\n[Controller Validation]\n";
    RUN_TEST(test_controller_empty_key);

    std::cout << "\n[List Operations]\n";
    RUN_TEST(test_lpush_and_lrange);
    RUN_TEST(test_rpush_and_lrange);
    RUN_TEST(test_lpop_and_rpop);
    RUN_TEST(test_lpop_empty_list_deletes_key);
    RUN_TEST(test_lrange_negative_indices);
    RUN_TEST(test_llen);

    std::cout << "\n[Set Operations]\n";
    RUN_TEST(test_sadd_and_smembers);
    RUN_TEST(test_sadd_duplicates);
    RUN_TEST(test_srem);
    RUN_TEST(test_sismember);
    RUN_TEST(test_srem_empty_set_deletes_key);

    std::cout << "\n[Hash Operations]\n";
    RUN_TEST(test_hset_and_hget);
    RUN_TEST(test_hset_overwrite_field);
    RUN_TEST(test_hdel);
    RUN_TEST(test_hgetall);
    RUN_TEST(test_hget_missing_field);

    std::cout << "\n[Type Safety]\n";
    RUN_TEST(test_type_command);
    RUN_TEST(test_wrong_type_get_on_list);
    RUN_TEST(test_wrong_type_lpush_on_string);
    RUN_TEST(test_set_overwrites_any_type);

    std::cout << "\n[Eviction with Mixed Types]\n";
    RUN_TEST(test_lru_evicts_across_types);
    RUN_TEST(test_reads_of_lists_sets_and_hashes_count_as_a_use);
    RUN_TEST(test_reads_remove_an_expired_list_set_or_hash);

    std::cout << "\n[AOF Persistence]\n";
    RUN_TEST(test_aof_basic_replay);
    RUN_TEST(test_aof_all_types);
    RUN_TEST(test_aof_rewrite_compaction);
    RUN_TEST(test_aof_rewrite_failure_keeps_old_file);
    RUN_TEST(test_aof_failed_writes_wait_and_are_retried);
    RUN_TEST(test_aof_rewrite_replaces_failed_writes);
    RUN_TEST(test_aof_deferred_writes_wait_for_flush);
    RUN_TEST(test_aof_deferred_write_errors);
    RUN_TEST(test_aof_rewrite_drops_buffered_records);
    RUN_TEST(test_aof_fsync_always_syncs_each_write_or_group);
    RUN_TEST(test_aof_fsync_everysec_syncs_in_the_background);
    RUN_TEST(test_aof_fsync_always_write_error_is_fatal);
    RUN_TEST(test_aof_no_log_on_failed_ops);
    RUN_TEST(test_aof_rewrite_preserves_ttl);
    RUN_TEST(test_aof_logs_absolute_expiry_times);
    RUN_TEST(test_aof_expiry_is_absolute);
    RUN_TEST(test_aof_old_relative_records_still_load);
    RUN_TEST(test_aof_rewrite_keeps_ttl_under_a_second);
    RUN_TEST(test_aof_eviction_is_logged);
    RUN_TEST(test_aof_lazy_expiry_is_logged);
    RUN_TEST(test_aof_replay_into_smaller_capacity);
    RUN_TEST(test_aof_replay_matches_live_randomized);
    RUN_TEST(test_aof_replay_uses_command_table);
    RUN_TEST(test_aof_replay_cuts_incomplete_last_record);
    RUN_TEST(test_aof_replay_refuses_damage_before_the_end);
    RUN_TEST(test_aof_values_with_spaces);

    std::cout << "\n[Command Table]\n";
    RUN_TEST(test_dispatch_is_case_insensitive);
    RUN_TEST(test_dispatch_checks_arity);
    RUN_TEST(test_dispatch_unknown_command);
    RUN_TEST(test_dispatch_replies);
    RUN_TEST(test_dispatch_appends_replies);
    RUN_TEST(test_dispatch_ping);
    RUN_TEST(test_dispatch_quit_closes_connection);
    RUN_TEST(test_dispatch_set_options);
    RUN_TEST(test_dispatch_set_rejects_bad_options);
    RUN_TEST(test_parse_int64_reads_as_redis);
    RUN_TEST(test_dispatch_strict_integer_arguments);
    RUN_TEST(test_dispatch_extreme_expiry_times);
    RUN_TEST(test_dispatch_write_flags);

    std::cout << "\n[Authentication]\n";
    RUN_TEST(test_constant_time_equals);
    RUN_TEST(test_auth_required_before_commands);
    RUN_TEST(test_quit_needs_no_auth);
    RUN_TEST(test_auth_without_a_password);

    std::cout << "\n[Transactions]\n";
    RUN_TEST(test_transactions_queue_and_run);
    RUN_TEST(test_transactions_abort);
    RUN_TEST(test_transactions_in_the_aof);
    RUN_TEST(test_aof_replay_drops_an_incomplete_transaction);

    std::cout << "\n[Counters and Several Keys]\n";
    RUN_TEST(test_incr_decr);
    RUN_TEST(test_aof_incr_is_logged_as_incrby);
    RUN_TEST(test_del_exists_several_keys);
    RUN_TEST(test_aof_del_several_keys_is_one_record);
    RUN_TEST(test_mget_mset);
    RUN_TEST(test_aof_mset_is_one_record);
    RUN_TEST(test_mset_evicts_after_its_record);

    std::cout << "\n[PTTL, PEXPIRE, PERSIST, DBSIZE]\n";
    RUN_TEST(test_pttl_pexpire_persist_dbsize);
    RUN_TEST(test_past_expiry_deletes_at_any_moment);
    RUN_TEST(test_aof_persist_and_past_expiry);

    std::cout << "\n[SCAN]\n";
    RUN_TEST(test_glob_match);
    RUN_TEST(test_scan_command);

    std::cout << "\n[FLUSHALL, FLUSHDB]\n";
    RUN_TEST(test_flushall_flushdb);
    RUN_TEST(test_aof_flushall_replays);

    std::cout << "\n[INFO]\n";
    RUN_TEST(test_storage_counts_as_redis_does);
    RUN_TEST(test_info_sections_and_command_count);

    std::cout << "\n[RESP3 and HELLO]\n";
    RUN_TEST(test_resp3_reply_types);
    RUN_TEST(test_hello);
    RUN_TEST(test_hello_with_a_password);
    RUN_TEST(test_client_subcommands);

    std::cout << "\n[Pollers]\n";
    RUN_TEST(test_poller_select);
    RUN_TEST(test_poller_epoll);

    std::cout << "\n[RESP Parser]\n";
    RUN_TEST(test_resp_parse_array);
    RUN_TEST(test_resp_parse_inline);
    RUN_TEST(test_resp_parse_incomplete);
    RUN_TEST(test_resp_parse_into_reuses_argument_strings);
    RUN_TEST(test_resp_parse_multiple_commands);
    RUN_TEST(test_resp_empty_array_is_skipped);
    RUN_TEST(test_resp_rejects_malformed_input);
    RUN_TEST(test_resp_rejects_oversized_input);
    RUN_TEST(test_resp_unauthenticated_limits);
    RUN_TEST(test_resp_inline_length_limit);
    RUN_TEST(test_resp_every_split_point);
    RUN_TEST(test_resp_serialize);

    std::cout << "\n==========================================\n";
    std::cout << "Results: " << passed << " passed, " << failed << " failed\n";
    std::cout << "==========================================\n\n";

    return failed > 0 ? 1 : 0;
}
