| Command | Mean Wall Time [ms] | Change | Factor |
|:---|---:|---:|:---|
| `Kova (std Map)` | 112.0 ± 15.3 |  |  |
| `Kova (std Map, checks=false)` | 84.6 ± 9.6 | -24.4% |  |
| `Rust (std HashMap SipHash)` | 79.5 ± 7.2 | -29.0% |  |
| `Rust (HashMap FnvHasher)` | 79.9 ± 4.3 | -28.7% |  |
