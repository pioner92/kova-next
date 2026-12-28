| Command | Mean Wall Time [ms] | Change | Factor |
|:---|---:|---:|:---|
| `Kova scalar (checks=true)` | 29.3 ± 1.0 |  |  |
| `Kova scalar (checks=false)` | 26.1 ± 1.6 | -10.7% |  |
| `Kova std::simd u32x4x2 (checks=true)` | 22.3 ± 0.8 | -23.7% |  |
| `Kova std::simd u32x4x2 (checks=false)` | 9.8 ± 0.3 | -66.5% | (3.0x faster) |
| `Rust -O3 (auto-NEON)` | 9.7 ± 0.5 | -66.7% | (3.0x faster) |
| `C clang -O3 (auto-NEON)` | 4.7 ± 0.4 | -83.9% | (6.2x faster) |
