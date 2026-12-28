#include "kv_engine.hpp"

#include <stdexcept>

namespace kv {

KvEngine::KvEngine(std::string name, WriteMode mode)
    : name_(std::move(name)), mode_(mode) {
    if (name_.empty()) {
        throw std::invalid_argument("KvEngine name must not be empty");
    }
}

KvEngine::~KvEngine() = default;

void KvEngine::put_bytes(const std::string &key, const std::vector<uint8_t> &value) {
    if (key.empty()) {
        throw std::invalid_argument("key must not be empty");
    }
    if (mode_ == WriteMode::Strict && entries_.find(key) != entries_.end()) {
        throw std::runtime_error("duplicate key in Strict mode: " + key);
    }
    entries_[key] = value;
}

void KvEngine::put_text(const std::string &key, const std::string &value) {
    std::vector<uint8_t> bytes(value.begin(), value.end());
    put_bytes(key, bytes);
}

bool KvEngine::remove(const std::string &key) {
    return entries_.erase(key) > 0;
}

std::vector<uint8_t> KvEngine::get_bytes(const std::string &key) const {
    auto it = entries_.find(key);
    if (it == entries_.end()) {
        throw std::out_of_range("missing key: " + key);
    }
    return it->second;
}

std::string KvEngine::get_text(const std::string &key) const {
    auto bytes = get_bytes(key);
    return std::string(bytes.begin(), bytes.end());
}

bool KvEngine::contains(const std::string &key) const {
    return entries_.find(key) != entries_.end();
}

size_t KvEngine::size() const {
    return entries_.size();
}

std::string KvEngine::describe() const {
    const char *m = (mode_ == WriteMode::Strict) ? "strict" : "upsert";
    return name_ + ":" + m + ":" + std::to_string(entries_.size());
}

WriteMode KvEngine::mode() const {
    return mode_;
}

double KvEngine::fill_ratio(size_t capacity) const {
    if (capacity == 0) {
        throw std::invalid_argument("capacity must be positive");
    }
    return static_cast<double>(entries_.size()) / static_cast<double>(capacity);
}

uint64_t fnv1a_cpp(const std::vector<uint8_t> &data) {
    uint64_t h = 14695981039346656037ULL;
    for (uint8_t b : data) {
        h ^= static_cast<uint64_t>(b);
        h *= 1099511628211ULL;
    }
    return h;
}

int64_t checked_div_cpp(int64_t a, int64_t b) {
    if (b == 0) {
        throw std::invalid_argument("division by zero");
    }
    return a / b;
}

} // namespace kv
