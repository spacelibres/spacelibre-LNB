# SpaceLibre-LNB 项目约定

- 所有产品源码、主机工具、固件、内核、驱动和板级支持均用 Rust。固件核心保持 no_std。测试脚本用 Python，禁止用 Python 实现生产功能。
- 以 Cargo.toml 的 package.version 为准。首版 0.0.0，每次新版本严格增加补丁号 1，不跳号。同步 Cargo.lock。
- 每版在 CHANGELOG.md 顶部新增中文条目，注明版本、日期、变更内容、验证结果与限制。不得把计划或仿真写成已完成的实测。
- 提交前运行 README 中的测试与交叉构建。未获明确指示不要发布版本。
