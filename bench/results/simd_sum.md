| Command | Mean Wall Time [ms] | Change | Factor |
|:---|---:|---:|:---|
| `Kova scalar (checks=true)` | 22.2 ± 0.7 |  |  |
| `Kova scalar (checks=false)` | 25.5 ± 5.1 | +14.5% |  |
| `Kova std::simd u32x4x2 (checks=true)` | 14.6 ± 0.4 | -34.2% | (1.5x faster) |
| `Kova std::simd chunks(4) (checks=true)` | 23.2 ± 0.7 | +4.6% |  |
| `Kova std::simd u32x4x2 (checks=false)` | 9.2 ± 0.2 | -58.4% | (2.4x faster) |
| `Rust -O3 (auto-NEON)` | 7.8 ± 0.9 | -65.0% | (2.9x faster) |
| `C clang -O3 (auto-NEON)` | 4.7 ± 0.3 | -78.9% | (4.7x faster) |
