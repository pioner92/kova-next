#pragma once

#include <cstddef>
#include <cstdint>
#include <string>
#include <unordered_map>
#include <vector>

namespace kv {

enum class WriteMode : int32_t {
    Strict = 0,
    Upsert = 1,
};

class KvEngine {
public:
    explicit KvEngine(std::string name, WriteMode mode);
    ~KvEngine();

    void put_bytes(const std::string &key, const std::vector<uint8_t> &value);
    void put_text(const std::string &key, const std::string &value);
    bool remove(const std::string &key);

    std::vector<uint8_t> get_bytes(const std::string &key) const;
    std::string get_text(const std::string &key) const;
    bool contains(const std::string &key) const;
    size_t size() const;
    std::string describe() const;
    WriteMode mode() const;
    double fill_ratio(size_t capacity) const;

private:
    std::string name_;
    WriteMode mode_;
    std::unordered_map<std::string, std::vector<uint8_t>> entries_;
};

uint64_t fnv1a_cpp(const std::vector<uint8_t> &data);
int64_t checked_div_cpp(int64_t a, int64_t b);

} // namespace kv
