#include <iostream>
#include <string>
#include <optional>
#include <charconv>
#include <cstdint>
#include <cstdio>
#include <fstream>
#include <memory>
#include <vector>
#include "InMemoryStorage.h"
#include "AOFLogger.h"
#include "AofManifest.h"
#include "Commands.h"
#include "Server.h"
#include "Version.h"

// Settings that would otherwise mean editing and rebuilding, e.g. a larger
// key limit for benchmarks or a separate port and AOF file for tests.
struct ServerConfig {
    int port = 6379;
    // Loopback: a server started with no options can't be reached from the
    // network. (Redis listens on every interface unless its config file says
    // otherwise, and relies on protected mode alone.)
    std::string bindAddress = "127.0.0.1";
    bool protectedMode = true;
    std::optional<std::string> password;    // none: clients needn't AUTH
    bool passwordInArgs = false;            // from --requirepass, which ps shows
    size_t maxKeys = 10000;
    // SIEVE: fewer misses than LRU on every trace measured, and a hit
    // writes nothing outside the entry (bench/results/after-memory-fixes)
    EvictionPolicy eviction = EvictionPolicy::SIEVE;
    bool appendOnly = true;
    std::string appendFilename = "appendonly.aof";
    // Redis's default: a power cut loses at most about a second of writes
    AOFLogger::FsyncPolicy appendFsync = AOFLogger::FsyncPolicy::EverySecond;
    std::string poller = defaultPollerName();
    size_t maxClients = Server::kDefaultMaxClients;
    size_t threads = 1;
    std::optional<SipKey> routingSeed;      // none: random, or the AOF manifest's
};

static void printUsage(std::ostream& out) {
    out << "Usage: kosh-server [options]\n"
           "  --port <1-65535>         TCP port to listen on (default 6379)\n"
           "  --bind <ipv4>            Address to listen on (default 127.0.0.1: this machine\n"
           "                           only); 0.0.0.0 listens on every interface\n"
           "  --protected-mode <yes|no>\n"
           "                           With no password set, refuse clients on other\n"
           "                           machines (default yes)\n"
           "  --requirepass-file <path>\n"
           "                           Clients must AUTH with the password in this file\n"
           "                           (one line, at most 512 bytes) before anything else\n"
           "  --requirepass <password> The same, given directly; other users on this machine\n"
           "                           can read it in the process list, so prefer the file\n"
           "  --maxkeys <n>            Keys to hold before evicting one (default 10000)\n"
           "  --eviction <sieve|lru>   Which key a full server evicts: SIEVE's choice\n"
           "                           (NSDI 2024), or the least recently used (default sieve)\n"
           "  --appendonly <yes|no>    Log writes to the AOF and replay it at startup (default yes)\n"
           "  --appendfilename <path>  AOF file (default appendonly.aof)\n"
           "  --appendfsync <always|everysec|no>\n"
           "                           When the AOF is synced to disk: before every reply,\n"
           "                           once a second, or when the OS decides (default everysec)\n"
           "  --maxclients <n>         Clients served at once; more are refused (default 10000)\n"
           "  --poller <epoll|select>  How to wait for sockets (default: epoll on Linux,\n"
           "                           select elsewhere; select serves about 1,000 clients)\n"
           "  --threads <1-256>        Event loops, one per thread, each owning a share of the\n"
           "                           keys (default 1). Above 1 needs Linux and epoll\n"
           "  --routing-seed <hex>     32 hex digits that fix which thread owns each key, for\n"
           "                           repeatable benchmarks (default: random at every start).\n"
           "                           Clients who know it can aim all keys at one thread\n"
           "  --version                Print the version and exit\n"
           "  --help                   Show this message\n";
}

// Parses a whole string as an integer in [min, max].
// std::from_chars, unlike std::stoi, rejects trailing garbage such as "80abc"
// and never throws, so bad input can't slip through as a partial number.
template<typename T>
static bool parseNumber(const std::string& text, T min, T max, T& out) {
    T value{};
    auto [end, ec] = std::from_chars(text.data(), text.data() + text.size(), value);
    if(ec != std::errc() || end != text.data() + text.size()) return false;
    if(value < min || value > max) return false;
    out = value;
    return true;
}

// The password in a file: its content minus one line ending. Reads at most a
// little more than the longest password, so a wrong path to a huge file
// can't take long. Returns why it can't be used, or "" if it can.
static std::string readPasswordFile(const std::string& path, std::string& password) {
    std::ifstream file(path, std::ios::binary);
    if(!file) return "cannot open '" + path + "'";
    std::string content(kMaxPasswordLength + 3, '\0');
    file.read(&content[0], static_cast<std::streamsize>(content.size()));
    if(file.bad()) return "cannot read '" + path + "'";
    content.resize(static_cast<size_t>(file.gcount()));
    if(!content.empty() && content.back() == '\n') content.pop_back();
    if(!content.empty() && content.back() == '\r') content.pop_back();
    password = std::move(content);
    return "";
}

// Why a password can't be used, or "" if it can. The messages never quote it.
static std::string passwordProblem(const std::string& password) {
    if(password.empty()) return "the password is empty, which would protect nothing";
    if(password.size() > kMaxPasswordLength) {
        return "the password is longer than " + std::to_string(kMaxPasswordLength) + " bytes";
    }
    if(password.find_first_of("\r\n") != std::string::npos) {
        return "the password must be one line";
    }
    return "";
}

enum class ParseResult { Run, Help, Version, Error };

static ParseResult parseArgs(int argc, char* argv[], ServerConfig& config) {
    for(int i = 1; i < argc; i++) {
        std::string option = argv[i];
        if(option == "--help" || option == "-h") return ParseResult::Help;
        if(option == "--version" || option == "-v") return ParseResult::Version;

        if(option != "--port" && option != "--bind" && option != "--protected-mode" &&
           option != "--requirepass" && option != "--requirepass-file" &&
           option != "--maxkeys" && option != "--eviction" &&
           option != "--appendonly" && option != "--appendfilename" && option != "--appendfsync" &&
           option != "--maxclients" && option != "--poller" && option != "--threads" &&
           option != "--routing-seed") {
            std::cerr << "Unknown option '" << option << "' (see --help)\n";
            return ParseResult::Error;
        }
        if(i + 1 >= argc) {
            std::cerr << "Missing value for " << option << "\n";
            return ParseResult::Error;
        }
        std::string value = argv[++i];

        bool ok = true;
        if(option == "--port") {
            ok = parseNumber(value, 1, 65535, config.port);
        } else if(option == "--bind") {
            // Numeric only, so a host name can't resolve to an address nobody meant
            in_addr address;
            ok = parseIPv4(value.c_str(), address);
            if(ok) config.bindAddress = value;
        } else if(option == "--protected-mode") {
            ok = (value == "yes" || value == "no");
            if(ok) config.protectedMode = (value == "yes");
        } else if(option == "--requirepass" || option == "--requirepass-file") {
            // Not the generic message below, which would print the password
            std::string password = value;
            std::string problem;
            if(option == "--requirepass-file") problem = readPasswordFile(value, password);
            if(problem.empty()) problem = passwordProblem(password);
            if(!problem.empty()) {
                std::cerr << "Invalid " << option << ": " << problem << "\n";
                return ParseResult::Error;
            }
            config.password = std::move(password);
            config.passwordInArgs = (option == "--requirepass");
        } else if(option == "--maxkeys") {
            // 0 is rejected: eviction assumes at least one key fits
            ok = parseNumber<size_t>(value, 1, SIZE_MAX, config.maxKeys);
        } else if(option == "--eviction") {
            if(value == "lru") config.eviction = EvictionPolicy::LRU;
            else if(value == "sieve") config.eviction = EvictionPolicy::SIEVE;
            else ok = false;
        } else if(option == "--appendonly") {
            ok = (value == "yes" || value == "no");
            if(ok) config.appendOnly = (value == "yes");
        } else if(option == "--appendfsync") {
            if(value == "always") config.appendFsync = AOFLogger::FsyncPolicy::Always;
            else if(value == "everysec") config.appendFsync = AOFLogger::FsyncPolicy::EverySecond;
            else if(value == "no") config.appendFsync = AOFLogger::FsyncPolicy::No;
            else ok = false;
        } else if(option == "--maxclients") {
            ok = parseNumber<size_t>(value, 1, 1000000, config.maxClients);
        } else if(option == "--threads") {
            ok = parseNumber<size_t>(value, 1, 256, config.threads);
        } else if(option == "--routing-seed") {
            // Not the generic message below, which would print the seed
            SipKey seed;
            if(!SipKey::parse(value, seed)) {
                std::cerr << "Invalid --routing-seed: it must be 32 hexadecimal digits\n";
                return ParseResult::Error;
            }
            config.routingSeed = seed;
        } else if(option == "--poller") {
            // Rejected here if this system has no such poller (no epoll outside Linux)
            ok = makePoller(value) != nullptr;
            if(ok) config.poller = value;
        } else {
            ok = !value.empty();
            if(ok) config.appendFilename = value;
        }
        if(!ok) {
            std::cerr << "Invalid value '" << value << "' for " << option << " (see --help)\n";
            return ParseResult::Error;
        }
    }
    // Each thread needs a wakeup it can watch alongside its sockets, an eventfd
    if(config.threads > 1 && config.poller != "epoll") {
        std::cerr << "--threads above 1 needs epoll (Linux); the poller here is " << config.poller << "\n";
        return ParseResult::Error;
    }
    if(config.routingSeed && config.threads == 1) {
        std::cerr << "--routing-seed needs --threads above 1: one thread owns every key\n";
        return ParseResult::Error;
    }
    // Each thread holds its share of the keys, and a share of none can't hold any
    if(config.maxKeys < config.threads) {
        std::cerr << "--maxkeys must be at least --threads: each thread holds its share of the keys\n";
        return ParseResult::Error;
    }
    return ParseResult::Run;
}

int main(int argc, char* argv[]) {
    // The log goes out a line at a time, as Redis's does, even when stdout is a
    // file or a pipe (systemd, docker logs), which the C library would
    // otherwise buffer a few KB at a time: a line would show up only once
    // dozens more had followed it, or never if the server were killed. A
    // write per log line costs little: lines are per connection, never per
    // command. (std::cout writes through stdout while synced with stdio, the
    // default.) Windows's C library treats line buffering as full buffering,
    // so there it is unbuffered.
#ifdef _WIN32
    std::setvbuf(stdout, nullptr, _IONBF, 0);
#else
    std::setvbuf(stdout, nullptr, _IOLBF, BUFSIZ);
#endif

    ServerConfig config;
    switch(parseArgs(argc, argv, config)) {
        case ParseResult::Help:  printUsage(std::cout); return 0;
        case ParseResult::Version: std::cout << "kosh-server " << kKoshVersion << "\n"; return 0;
        case ParseResult::Error: return 2;
        case ParseResult::Run:   break;
    }

    // AOF persistence is optional. Every write reaches the OS before its reply,
    // so it survives a process crash; --appendfsync decides when it reaches
    // the disk, which is what survives a power cut. With several threads each
    // has a file of its own: see AofManifest.h.
    SipKey routingKey = config.routingSeed ? *config.routingSeed : SipKey::random();
    const char* routingFrom = config.routingSeed ? "fixed by --routing-seed" : "random";
    bool writeManifest = false;
    if(config.appendOnly) {
        AofLayout layout = checkAofLayout(config.appendFilename, config.threads);
        if(!layout.error.empty()) {
            std::cerr << "Cannot start: " << layout.error << "\n";
            return 1;
        }
        if(config.threads > 1 && !layout.fresh) {
            // The files were written with the manifest's key, so another one
            // would look for their keys on the wrong threads
            if(config.routingSeed && !(*config.routingSeed == layout.routing_key)) {
                std::cerr << "Cannot start: --routing-seed isn't the one this data was written with, which is in "
                          << manifestPath(config.appendFilename) << "; leave the option out to use that one\n";
                return 1;
            }
            routingKey = layout.routing_key;
            if(!config.routingSeed) routingFrom = "from the AOF's manifest";
        }
        writeManifest = layout.fresh;
    }
    const Router router(config.threads, routingKey);

    std::vector<std::unique_ptr<AOFLogger>> aofs;
    std::vector<AOFLogger*> aofPointers;
    if(config.appendOnly) {
        for(size_t i = 0; i < config.threads; i++) {
            const std::string path = config.threads == 1 ? config.appendFilename : shardAofPath(config.appendFilename, i);
            aofs.push_back(std::make_unique<AOFLogger>(path));
            if(!aofs.back()->isOpen()) {
                std::cerr << "Cannot open AOF file '" << path << "'\n";
                return 1;
            }
            aofPointers.push_back(aofs.back().get());
        }
    }
    // Last, so that a manifest always means every file exists
    if(writeManifest) {
        const std::string problem = AOFLogger::writeFileAtomically(manifestPath(config.appendFilename),
                                                                   formatManifest(config.threads, routingKey));
        if(!problem.empty()) {
            std::cerr << "Cannot start: " << problem << "\n";
            return 1;
        }
    }

    // One storage per thread. The limit is split so that the shares add up to
    // exactly --maxkeys.
    std::vector<std::unique_ptr<InMemoryStorage>> shards;
    std::vector<InMemoryStorage*> shardPointers;
    for(size_t i = 0; i < config.threads; i++) {
        const size_t share = config.maxKeys / config.threads + (i < config.maxKeys % config.threads ? 1 : 0);
        shards.push_back(std::make_unique<InMemoryStorage>(share, aofPointers.empty() ? nullptr : aofPointers[i], config.eviction));
        shardPointers.push_back(shards.back().get());
    }

    // Restore state from previous session. Each file holds only its own
    // thread's keys, so the order of the files doesn't matter.
    if(config.appendOnly) {
        size_t loadedCommands = 0;
        for(size_t i = 0; i < config.threads; i++) {
            AofLoadResult loaded = replayAOF(*shards[i], *aofs[i], config.threads > 1 ? &router : nullptr, i);
            if(!loaded.ok) {
                std::cerr << "Cannot start: " << loaded.error << "\n";
                return 1;
            }
            if(loaded.truncated_bytes > 0) {
                std::cerr << "Warning: the AOF ended with an incomplete record or transaction (the "
                             "server stopped while writing it); cut off its " << loaded.truncated_bytes
                          << " bytes";
                if(config.threads > 1) std::cerr << " from " << aofs[i]->getFilename();
                std::cerr << "\n";
            }
            loadedCommands += loaded.commands;
        }
        std::cout << "Loaded " << loadedCommands
                  << (loadedCommands == 1 ? " command" : " commands") << " from the AOF\n";
        // After the replay, which writes nothing worth syncing
        for(auto& aof : aofs) aof->setFsyncPolicy(config.appendFsync);
    }

    const char* fsync_name = config.appendFsync == AOFLogger::FsyncPolicy::Always ? "always"
                           : config.appendFsync == AOFLogger::FsyncPolicy::EverySecond ? "everysec" : "no";
    std::cout << "Max keys: " << config.maxKeys
              << " (eviction: " << (config.eviction == EvictionPolicy::SIEVE ? "sieve" : "lru") << ")"
              << " | AOF: ";
    if(!config.appendOnly) std::cout << "disabled";
    else if(config.threads == 1) std::cout << config.appendFilename << " (fsync: " << fsync_name << ")";
    else std::cout << config.appendFilename << ".shard-0 to -" << config.threads - 1 << " (fsync: " << fsync_name << ")";
    std::cout << "\n";
    if(config.threads > 1) std::cout << "Routing of keys to threads: " << routingFrom << "\n";

    Server server(config.port, shardPointers, aofPointers, router, makePoller(config.poller), config.maxClients);
    server.setBindAddress(config.bindAddress);
    server.setProtectedMode(config.protectedMode);
    if(config.password) {
        server.setPassword(*config.password);
        if(config.passwordInArgs) {
            std::cerr << "Warning: other users on this machine can read --requirepass in the "
                         "process list; --requirepass-file keeps the password out of it\n";
        }
    }
    if(!server.start()) return 1;   // start() said why

    // Serve until a stop signal (exit code 0), or until the AOF fails for good
    // with --appendfsync always (exit code 1)
    server.run();
    return server.exitCode();
}
