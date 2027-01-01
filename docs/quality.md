# 文件、数据与验证规范

## 硬件基线与软件版本

LNB 冻结硬件为 [V1](../hardware/lnb-v1/README.md)。[冻结清单](../hardware/lnb-v1/V1.lock.json)记录本次工程、物料、制造与评审文件的 SHA-256。软件版本由 Cargo.toml 和 Cargo.lock 确定。Git 标签 V1 固定硬件快照，不表示软件发布或工厂放行。对照试验版本查历史提交及 CHANGELOG，同一硬件修订只维护一套工程。[V2](../hardware/lnb-v2/README.md)是另一个硬件修订，保留 V1 冻结证据。需要变更冻结硬件时应明确新修订，保留原标签和原始证据。

## 提交检查

每次提交的版本由 `Cargo.toml` 的 `package.version` 决定。`Cargo.lock` 的本项目条目与之相同。补丁号从零连续递增。变更记录日期采用有效的 YYYY-MM-DD，不能倒退。新增记录必须保留以前所有条目的原文。在“验证”中写实际执行结果，避免把设计目标写成结果。

- [暂存区检查](../tests/check_version.py)读取 HEAD 与本次提交的 Git 索引。工作区中尚未暂存的变更不会补进提交。失败时返回非零退出码，不改写任何文件。此检查只核对结构和一致性，验证结论仍需比对原始日志。
- 本地克隆可用 `git config --local core.hooksPath tests/hooks` 启用[提交前检查](../tests/hooks/pre-commit)。若已有自定义钩子，保留原配置并在原钩子中调用相同的检查。默认使用 python3，其他解释器可用 `git config --local lnb.python "解释器绝对路径"` 指定 Python 3.11 以上版本。Git 不会把这些本地配置复制到新克隆。
- `python tests/verify.py` 在本地和 CI 逐笔核对完整提交历史。每笔都与其第一父提交比较，合并前的各分支也逐笔核对。可选环境变量 LNB_BASE 必须是待验历史中的祖先。GitHub 拉取请求的临时合并只核对版本三文件与提交分支一致，避免把临时合并多算一版。工作区有已跟踪文件的改动时，同时要求暂存版本通过且版本三文件没有未暂存的差异。

## 编译与清理

- 每次编译只留一套最新验证通过的成果，不按日期、提交或版本号另存副本。验证时在本项目 `target/.verify-*` 的独立目录内构建，关闭 Rust 增量编译和测试字节码缓存。完成后仅更新 [README 列明的成果](../README.md#编译成果保留规则)，最后更新散列清单。清单用于文件核对，不能证明硬件可以烧录或投产。
- 若构建、测试、证明或输出完整性检查失败，保留上次成功版本。文件占用导致更新失败时回退已替换的文件。完成或失败后立即清理本次临时目录。若断电或进程被强制终止，先确认没有正在运行的构建，再核对清单、路径和目录归属，清理已失效的临时文件。不要跟随符号链接或目录联接。
- 临时运行 Cargo 时使用本次专用的 `CARGO_TARGET_DIR`。清理旧构建先用 `cargo clean --dry-run --verbose --target-dir <本次专用目录>` 核对范围。不要清空项目根目录、共享缓存、Lean 依赖、工具链、原始数据或验证证据。不得把 `target/plan/`、`data/raw/`、`data/derived/` 当成编译缓存。
- 不得使用 `git clean` 清理编译成果。Git 忽略规则保留 `/target/*`，按项忽略内容。忽略整个父目录可能让只指定一个缓存文件的清理扩大到整个目录。不得对默认 `target` 执行整目录清理。

## 归档边界

|目录|允许内容|
|---|---|
|firmware/src/|Rust no_std 固件核心|
|firmware/src/ifd_session.rs|仅离线重放一轮 ADI 观测。输入、输出及超时定义见[验证规格](verification.md#单轮诊断联检)。监控 tick、ADC tick、样本号分别记录，不以到达时间补造采样时间。|
|firmware/board/|唯一 V1 板级 Rust 启动程序、链接脚本和 U7 引脚表。ELF 仅写入 Cargo 目标目录|
|hardware/ifd/adi/fpga/|AMD 工程 Tcl、板级 XDC 和逐球分类。构建写到新的 data/derived/ 子目录，禁止提交许可证、缓存、原厂 IP 产物或未验证位流。|
|tools/sdr/src/|接收卡离线 Rust 启动 ROM 输出、数字下变频参考、SLIF 数据检查和只读设计计算。测试向量只在临时目录。用户派生文件置于 data/derived/ 下的新目录，禁止覆盖。|
|tools/plan/src/|Rust 规划工具。新工具独立建目录|
|tools/mcp/src/、tools/model/src/|只读 MCP 和共享计算模型|
|proofs/|Lean 规格与 mathlib 依赖锁，忽略本地 .lake 缓存|
|.agents/skills/|仓库级 AI 技能，每项技能独立目录|
|hardware/lnb-v1/|设计说明；后续按 schematic、pcb、bom、fabrication 分类，制板输出按硬件修订号隔离|
|hardware/lnb-v2/|V2 唯一设计入口。ports.csv 是接口目标，control-pins.csv 是候选引脚，migration.csv 按原位号分组，qualification.csv 按用途登记候选及缺证。不得充当装配 BOM、生产网表或出货记录|
|hardware/ifd/|配套接收卡的系统设计及与 LNB 的接口约定。adi/ 保存优先 ADI 设计、嘉立创单页原理图、同工程 pcb/ 板图以及 review/ 下两侧网表、引脚表、布线预览与原始检查报告，电源表和寄存器表仅供评审。sdr/ 保存国产备选目标、功能图、接口表、信号处理和验证要求，不混入原厂文件、批次实测或旧图导出。SpaceLibre-IFD/ 保留早期 TI 嘉立创源工程，review/ 保存对应 PDF、网表、电气检查、重叠报告、物料与引脚表及 SHA-256 清单。修改图纸必须重新导出和复核，再更新清单。单独管理成熟度，不能写入 V1 冻结目录或制造包|
|docs/|工程规范、接口、方法说明|
|data/reference/|经评审的计算基准与同名来源说明。改动应列出旧值、新值、依据及影响|
|data/raw/<采集编号>/|本地原始仪器文件及采集清单，禁止 Git 自动收录，须另行备份|
|data/derived/<分析编号>/|本地处理结果，引用原始编号、原始散列、代码提交与参数|
|tests/|Python 验证，测试用合成输入仅存临时目录|
|tests/hooks/|Git 钩子入口，只启动 Python 检查，解释器路径保存在本地 Git 配置|
|hardware/lnb-v1/pcb/V1-review/simulation/|V1 仿真电路、测试环境、输入假设及经复核的仿真结果。运行输出先写入新的 V1_SIM_OUT，不写 data/raw。|
|target/plan/run-<ID>/|按运行编号保存的计算结果，编译清理不得删除，禁止存放原始记录|
|target/release/、target/<目标架构>/release/、target/verified.json|唯一保留的已验证编译成果和清单，不入库|
|target/.verify-*/|验证过程的临时目录，结束时清理，不入库|

根目录仅放项目入口、版本、构建和仓库规则文件。新增类别先更新规则与测试。测试按 Git 索引检查，提交前先暂存目标文件。

## plan 输入输出协议，第 1 版

统一验证成功后，在仓库根目录执行 `./target/release/plan --run ID`。ID 为 1～48 个 ASCII 字母、数字、下划线或短横线。每次使用新编号。禁止传路径、空值、未知选项或额外参数。下面的退出码针对 plan 可执行程序。

|退出码|含义|
|---|---|
|0|标准输出仅一行清单相对路径。完整运行须具备可解析清单和两个完整 CSV|
|1|目录冲突或文件系统错误。错误写入标准错误，保留已有文件，失败目录不可作为有效结果|
|2|参数不合规。标准错误输出用法，不生成文件|

- manifest.toml 记录 schema、kind=calculated、软件版本、编号、参考频率和中频。禁止将计算输出改标为实测。
- channels.csv 保持 UTF-8 BOM、逗号分隔、CRLF、表头加 8 行，CH 依次 1～8，N 为整数，INT_H_201 和 INT_L_200 为十六进制字节，其余数值单位 MHz。RF 和 Image 为频槽范围，RF_test 为计划注入点。参考表来源见 [channels.toml](../data/reference/channels.toml)。
- budget.csv 为 UTF-8 无 BOM、逗号分隔、CRLF、表头加 6 行。依次为输入损耗、芯片增益、总增益、级联噪声系数和 240 MHz 积分噪声功率，单位见表头。后三列保留两位小数。验证容差 0.005001 dB 仅用于舍入。
- 模型取值见 [设计说明第 4 节](../hardware/lnb-v1/design.md)。0.2/0.4/0.7 dB 为输入损耗假设，两个 2 dB 为链路损耗假设。器件采用手册典型值。热噪声密度近似 −174 dBm/Hz，未计天线温度、干扰、实际失配与接收机噪声。计算结果不能证明板卡达标。

## 实测记录

1. 采集前写明目的、通过阈值、频率和功率范围、参考面、带宽、增益档与不确定度评估方法。记录采集编号、UTC 时间、操作者、板号及修订、固件提交、仪器型号和序列号、校准状态、接线、温度及单位。
2. 保留仪器原始导出，包括失败、超量程和异常结果。首次导入记录文件名、字节数、SHA-256 并制作独立备份。任何修正保存在派生目录。散列只用于发现文件变化。禁止用设计目标、手册典型值或插值补齐实测。
3. 缺失值在派生表保留空字段并记录原因。低于噪底写明检测限及不等式。无有效来源或仪器未校准时标记待复核，不能判合格。若需仿真，单列模型版本、输入和求解配置，标注 simulated。未测项明确写未测。
4. 报告须包含样本数、失败次数、排除依据、测量不确定度与原始记录索引。原始记录缺失时不生成结论。当前仓库没有实测数据。

## 每次改动

执行 `python tests/verify.py`。检查主机和目标库构建、输入拒绝、输出基准、预算复算、归档和版本。记录命令、环境、结果与限制。任何失败先定位原因再复测。软件回归、交叉编译、硬件实测和 DFM 各自独立。没有执行的项目不得标为通过。

## SDR 工具输入输出

[ifd-sdr](../tools/sdr/src/main.rs) 在 sdr 特性下构建。adi 计算主版调谐字和时钟，plan 计算国产备选，均显式指定 V1 或 V2 及槽 1～8。coefficients 和 ddc 限国产方案。coefficients 输出定点 ROM。ddc 只读规范化输入，输出新建的无头 .iqw 交错字，禁止覆盖已有文件。临时 .iqw.partial 需与目标同目录并支持硬链接。inspect 只读完整 SLIF 2 或 SLIF 3 文件。deframe 将带诊断头的 JRXD 转成 SLIF 3，extract 按零起带号提取 .iqw，均只发布到新文件，出错清理本次 .partial。remap 按 1、2、4 生成 FPGA 连接表。详见[记录规范](../hardware/ifd/sdr/interface.md)。成功退出 0，标准输出单行 JSON。输入或 I/O 错误退出 2，标准错误单行 JSON。测例使用独立临时目录，派生数据禁止写入 data/raw。MCP lnb_sdr 只做设计计算和有界内存向量检查，不读文件。
