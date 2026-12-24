# SpaceLibre-LNB

[GitHub 仓库](https://github.com/spacelibres/spacelibre-LNB) · [设计说明](LNB-V1.md) · [频率表](channels.csv) · [变更记录](CHANGELOG.md)

单信道 Ku 接收板。采用 ADL8107 和 ADMV4640，25 MHz 参考，八个可选频槽，固定中频窗口 1850～2100 MHz。硬件方案代号 V1 与软件版本独立。

## 工程结构

- `src/lib.rs` 是纯 Rust 的 no_std 固件核心，提供选台、寄存器写入序列、衰减编码和锁定状态解析。尚未绑定 MCU、SPI 外设、启动代码或引脚。
- `src/main.rs` 是 Rust 主机程序，输出八信道 CSV 和增益、噪声预算。所有频率以 MHz 表示。
- `tests/` 只放 Python 测试与验证脚本。CI 调用 Cargo 和 Python，不在工作流中实现业务逻辑。

## 本地验证

需要 Rust stable、Cargo、Python 3.11 及以上版本。仅使用标准库。命令在仓库根目录执行。

```text
cargo run --locked --bin plan -- channels.csv
python -m unittest discover -s tests -v
rustup target add thumbv6m-none-eabi
cargo build --locked --lib --target thumbv6m-none-eabi
```

首条命令重建频率表，可改用其他输出路径。测试使用临时目录，不覆盖基准表。最后两条用于 Cortex-M0/M0+ 库的交叉构建，尚无可烧录镜像。

## 版本和变更记录

Cargo.toml 的 package.version 是唯一版本源，固件和主机程序自动读取。首版 0.0.0，之后每个新版本只将最右一段加一，例如 0.0.1、0.0.2、0.0.3。提交次数与版本号独立。

每个新版本同步更新 Cargo.toml、Cargo.lock 和 CHANGELOG.md，在最上方增加日期、具体变更、验证和限制。保留历史记录。发布标签使用 v0.0.N，必须匹配当前版本。设置 LNB_BASE 为上一版本的 Git 引用可检查相对上版的增量。
