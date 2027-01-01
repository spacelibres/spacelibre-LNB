---
name: spacelibre-lnb
description: 审查 ADI 主版与国产备选、国产控制 SoC 的 LNB V2 和 SpaceLibre-IFD 单通道 PCIe 接收卡设计，为 SpaceLibre-LNB 回放 CH4/CH6 IQ 录波，分析功率谱、瀑布图和候选频偏，计算 ADMV4640 寄存器与预算，审查项目算法和 Lean 验证结果。
---

从仓库根目录读取 AGENTS.md、docs/quality.md 和 docs/verification.md。硬件版号读取 hardware/lnb-v1/V1.lock.json，见 hardware/lnb-v1/README.md。软件版本以 Cargo.toml 为准。先核对冻结清单，严格区分询价、首板下单、上电和整机验收。

- 评审 U25 启动时核 C220 为村田 GCM21B5C2A393GE02L、39 nF ±2%。核对 42 颗村田 0805 的 84 个钢网开口，C218 独立复核。只读 lnb_ifd_multiband 的 charge_case 按顺序给总电容上界 µF、5 V 后负载 mA 和建立供电电流前的总延迟 µs。仅在线性升至 5 V 后恒流的负载上界适用，条件缺失则省略。核对 entry.timer_us、charge_upper_us、charge_before_timer。对照原 22 nF、上电直载、分段加载及两处短路。不能把软件运行上限 1696 mA 当作启动保证，不能把延长消隐当作实板保护合格。

- 按 docs/quality.md 的编译与清理规则执行。统一用 python tests/verify.py 生成唯一一套最新成果，核对 target/verified.json 版本和散列。失败保留上一套。临时 Cargo 调试使用专用输出目录，结束及时清理。禁止清理计算记录、原始录波、验证证据或其他工程的缓存。

- 每次提交都核对 HEAD 的软件版本，只将补丁号加 1。同步 Cargo.toml、Cargo.lock 和 CHANGELOG.md，顶部只增一条中文记录，依次列出变更、验证和限制。暂存后执行 python tests/check_version.py --staged、python tests/verify.py 及 README 交叉构建。核对 MCP 初始化响应的 serverInfo.version 和工具结果中的 version。补写验证结果后再次暂存检查。提交后报告版本、提交号和记录链接。硬件标签和发布授权单独管理。

- 每次先读 docs/receiver.md，核对天线、时钟、电源、热、时序、采样、制造及失效传播。按文档用只读 lnb_receiver 回放 steps、同长度 clocks、tim2 与可选 blocks。按 docs/receiver.md 传每步九个寄存器和粘滞故障位。tim2 为更新高字前值、CNT、更新高字后值与 UIF/失续位。检查 docs/system.md 及 firmware/board/u7-pins.csv，分清实装布线、SWD 时钟程序、离线接收控制与外机职责。缺测用 null，绝不补正常值。核查 36 个 ngspice 负载工况时分别报告 HSE 零个、J4.18 四个边界偏离，不能推定 30 pF 是实测值或接收机上限。核验 HSE 切回、CSS、计时器异常时拒收并换轮次。分开报告本地频率、采样历元和空口载波，验证关射频前关闭 U2 参考，验证采样和周跳标志。硬件观测缺失时标未知，合成故障数据只作回归。不得把 USB 常电等同于实测 25 MHz 连续或 ADC 同步。

- 机械检查以 V1 左下为原点，M2 四个 Ø2.40 mm 非金属化孔中心在 x=3/62、y=3/52 mm。核对四层铜、两面丝印和开窗避让半径 2.60 mm。J3 原有两个 Ø0.60 mm 孔另算。LINE 和 ARC 都要统计。用 lnb_thermal 场景 0 的 arc_degrees 核对 323 段电源弧，按弧长求电阻，另查 land_edges 的 41 条焊盘扩散假设与 Gerber 覆盖，禁止把分支裁进弧段。复查 L1 六段直线、L2 两段引出及回流，不能把圆角、仿真或 DRC 视为实测回波。四层一阶 HDI。只允许 RF_IN、IF_PORT 在 L2 各 1.15 mm，四个 Ø0.10/0.26 mm L1–L2 填铜盲孔。核对独立盲孔表、环形地、五个钢网开口和板厂签核，不得把贯穿孔当盲孔。
- 仅使用 V1 126 件版。按 UG-1644 图 10 检查 U3/VCO、U4/RX、U27/CP ，V1 采用 10 µF 输入输出、100 pF 软启动。工厂按 hardware/lnb-v1/fabrication/V1 全装，J1/J2 指定 I-PEX MHF 7S 20981-001E-02 / C3172691，顶面 SMT，另配两根 8-22-0127。20449 仅为 3D 占位，禁止代用。lnb_iq 的 V1-3313-MHF7S-L1-traces-only 仅算 L1 均匀馈线 2.381/6.951 mm，connector_modeled=false，不得称为插座实测回波，禁止缺料交付。使用 tests/check_v1_copper.py 复查四层连通性。J4.20 接 PA5，默认高阻，21～23 悬空。禁止沿用旧监控或保护接口。

- 正式 V1 回归用 lnb_iq 逐一读取槽 4 和 6，检查 result.v1_replay 的模型、文件指纹、九个 case、未放行状态和采样覆盖。重新执行时按 docs/iq.md 用新编号，两槽均完成后运行 tests/check_recordings.py。不得将差分功率比称为误码率、抑制度或实板灵敏度。元件按 V1-bom.csv 的 ref 和 part_name_en 检索，G1 为有源振荡器，U7 运行目标为 PH0 数字旁路共用 G1，Y2 已移除，S1/S2 为 BOOT/RUN。

- 用 V1.pdf、P1.esch2 和 test_v1_schematic 检查实线端点。复核 lnb_section 截面输入与理想端接假设。检查标注时运行 tests/check_v1_artwork.py，核对原理图第 02 区、正面 25 MHz G1 一行右侧的四个大焊盘和背面 G1 REF。J4.18 是随 USB 常电运行的高阻负载用输出。对照 V1-review/README.md 记录两面丝印到开窗轮廓和外接矩形的距离。未见样机时只报告文件一致性。

- 实际录波按 docs/iq.md 操作。查询使用 lnb_iq，slot 仅支持 4 或 6。读取 kind=derived，先检查覆盖范围、来源与校验状态。返回 isError 时禁止编造结果。需要图表时运行 iq 并用新编号保存。不得把含噪功率宽度当作发射带宽、把强峰当作卫星多普勒或把注入测试当成观测。禁止上传原始录波。

- 时间与周跳用只读 lnb_continuity，blocks 九列及标志见 docs/verification.md。必须使用真实同步计数、时间戳、锁定观测和累计相位，缺失时报告未知。仅 Track 可连接，Slip 是候选。不得补写原始 IQ。
- 设计或审查国产 LNB V2 时先读 hardware/lnb-v2/README.md、qualification.md、qualification.csv、control-pins.csv、ports.csv 和 migration.csv。用只读 lnb_v2 输入整数 slot 1～8，核对科塔 KTD1025QA 八档 LO、镜像、2000 MHz 中频、共参考和电源许可。KTD358 与 KTD1025QA 仍需询证。lo_over_ref 不是寄存器，禁止套用 V1 的寄存器、固件或生产包。重算全装数量，检查动态降档、断钟、掉电与外控。缺射频原厂表、批次产地、基板和测试记录时明确未验证。不得把候选或局部合并当作量产结论。
- SDR 主版先读 hardware/ifd/adi/README.md、power.csv、registers.csv，核对嘉立创网表、引脚表、散列与未闭合线路。用 lnb_sdr 传 variant=ADI、lnb_revision=V1 或 V2、slot=1～8，或 ifd-sdr adi V1 4。检查 pll2 的 32 组外部 RC 模型，不能代替实测锁定和相噪。核 2950 MS/s、负频折叠、八抽一、两路 JESD204B、SLIF 2 格式 2、每对 8 tick。可传 headers，拒绝 raw_words。资料与报价、数学和电路、ERC 和 PCB 放行须分开。
- 国产备选传 variant=CN，旧调用缺省 CN。SDR 全高插卡先读 hardware/ifd/sdr/README.md、interface.md、validation.md 和板间表。只读 lnb_sdr 必须同时给 lnb_revision 和 slot。可选 raw_words（193～1024 字）和 headers（1～8 个 64 字节数组）分别检查定点输出和块头，不证明二者同源。核八路 JESD、59 相位、SLIF 2、ADC tick 与复样本 4 比 1、失锁和 DMA 断段。用 ifd-sdr 的 plan、coefficients、ddc、inspect 做离线复核。tests/check_sdr_recordings.py 需要本地两份带指纹录波。合成中频不能代替实测。原理图和批次产地要核 handoff.csv 和 parts.csv。LNB V2 等参数，不能改冻结 V1。
- 复核原图 TI 方案时，读 hardware/ifd/README.md 和 hardware/ifd/lnb-interface.csv。调用只读 lnb_ifd，slot 为 1～8 的整数，显式传 lnb_revision 为 V1 或 V2。省略仅复现旧 V1 计算。核对 V1 1975 MHz 预置 0 与 V2 2000 MHz 预置 1、错档风险和切换断段。逐项核对对应 LNB 的 J2、J4、时钟负载、锁定、频槽几何中点与论文网格、PCIe 和持续写盘。ratio 为分子及分母。J4.20 预留不驱动，没有本轮硬件事件不得给出 Stream 结论。区分计算、候选器件与实测，禁止修改 hardware/lnb-v1/ 或以板名代替放行结论。
- 审查 IFD 时核对 hardware/ifd/review/README.md、原理图、原厂停产通告和可订购料号。重导嘉立创网表与检查，逐脚核对再更新散列。保留真实的未接边界和警告。不要把同尺寸替代件当成引脚兼容。
- 先读 hardware/ifd/adi/startup.md、fpga/README.md 和 U6.csv。只读 lnb_ifd_boot 的 steps 是 1～256 个 0～511 整数，从关闭态开始。按位核对请求、数字 PG、模拟 PG、参考、时钟配置、ADC 配置、链路、DMA、故障。未知状态不能填通过。位 8 的诊断 FIFO 许可禁止当作实采授权。重跑 test_ifd_boot.py、check_ifd_power.py。新导出的同版 ZIP 交 check_ifd_copper.py 和 check_ifd_dc.py 核对。不得把离线仿真、XDC 或 Tcl 当作硬件验证或可烧录文件。
- 联检用只读 lnb_ifd_session，按 docs/verification.md 的单轮诊断联检传 slot、lnb_revision、epoch、timeout_ticks 和 1～256 组 tick、word、health、header。逐项核复位、PCIe、功率、温度、LO、采样时钟、跟踪、DMA 空间。未观测位清零。无块填 null，不把故障后的块拼回上一轮。核对首故障、计数和三个放行标志始终为 false。对照 test_ifd_session.py、check_sdr_recordings.py 的独立负例，严禁把合成块或掩模结果标为实板接收。
- ADI 板图在 hardware/ifd/adi/SpaceLibre-IFD-ADI/pcb/PCB1.epcb2，与同工程 sch 联动。按 PCB.md 复查 J3 定义、两份导出网表、铺铜和未豁免的 pcb-drc.json。执行 tests/test_ifd_pcb.py 对应的 unittest 发现测试。电源分区接通不表示有稳压和正确时序。禁止把板图预览用作制造文件。
- 接收卡 J3 → F1 → U25 → R111 → U7/U8 按 hardware/ifd/adi/entry.md 复查。只读 lnb_ifd_multiband 可传同一轮 DIG_PG 建立后的 slot_window，依次为 12 V 最低 mV、最高 mV、峰值 mA、最大绝对变化率 mA/µs、其他插槽轨合计峰值 mW、全程 DIG_PG 高的布尔值。没有记录就省略。查看 entry.power_chain_match，缺测不能认定通过。过载或失锁须丢弃采集轮次。不得由此授予上电、采集或制造许可。入口钢网、地孔和出线须用新导出 ZIP 重跑铜图和供电检查。
- 接收卡 C219 在 SW_OUT，U7、U8 的八颗输入电容在 VIN12_F。R110 为 2490 Ω，软件限值仍为 1696 mA。复核 R111 的压降、脉冲能量和端温。lnb_ifd_multiband 可传 series_case，依次为初始 mV、SW_OUT 峰值 mV、完整激励 ns、下游最小 µF、C219 最大 µF 和附加误差 µV。不能用检测后延迟代替完整时长，缺边界时省略。damped_upper_uv 包含隔离后电荷转移，仅用于设计。保留低电容越限反例，核对 startup.md 的导出散列并重跑 tests/check_ifd_power.py。
- U25 欠压 R105 用 475 kΩ，过压 R107 改用 470 kΩ，禁止合并贴装。复核第 30 区的可见阻值、两份网表和 BOM。lnb_ifd_multiband 的 surge_bounds 仅供设计筛查，依次为最大电压上升率 mV/µs、总隔离时间 ns、额外上冲与误差 µV。缺依据就省略。分别核对 entry.trip_mv、recovery_mv、surge_upper_uv 和 surge_below_limit。不得把器件手册的关断时间直接当作本板总延迟或用电流斜率替代电压斜率。启动锁断、过压恢复和运行电流是三种不同条件。
- 接收卡 P1 的 363 个未联网引脚必须逐一匹配可见 NO_CONNECT，核对 hardware/ifd/adi/PCB.md 和 fpga/pins.md 的配置条件。用 tests/check_ifd_package.py 对照原始 AMD 包，核对 R44～R47 与 12 个永久闲置 GTH RX 球的 L2 回路。不得将接地对分给新 IP。U2 H10 必须使用内部参考。U6 若增加需要 VREF 的输入标准则重新设计。U6 无外部温度传感 IC 时 T13、T14 必须分别经已有地孔接地。U7 并联补偿不可断开。
- 接收卡双面机贴先读 hardware/ifd/adi/stencil.md 与 stencil.csv。只读 lnb_ifd_stencil 输入 area_um2、perimeter_um、width_um、foil_um。面积与有效宽度向下取整，周长与厚度向上取整。不得用异形轮廓外接框代替有效宽度。检查 area_ok 和 aspect_ok，production_approved 恒假。以同版原始 ZIP 跑 tests/check_ifd_power.py，核对正面 2070 和背面 15 个开口、J1/J4 减薄边界、盲孔填铜与 R102/R103 端接。禁止复用 0.0.45 的 GTP。
- 接收卡 J3 的 11、12 号指中心距固定 3000 µm。用 lnb_ifd_key 输入 left_um、right_um、slot_um、offset_um 四个整数。标称 700、700、1900、0 对应两侧各 200000 nm，未达 300000 nm 工程规则。核对硬件 PCB.md、三孔 GKO 轮廓和原始 Gerber。区分 14 mil 铺铜退距与 SMD 间距。用 tests/check_ifd_copper.py 检查 24 处内孔净距至少 0.35 mm，单列四个键槽报错，另核其余板边。对 U6 逐球核验 GTL/GTS/GTP 直径 0.50/0.65/0.50 mm，禁止用同名库件覆盖自建封装。检查两面各两段通窗、64 根触指轮廓、内层避空、短指无引条及禁钢网，禁止用名义尺寸替代精锣、斜边或板厂签核。
- IFD 所有线网转弯只能用相切圆弧。按 docs/verification.md 向只读 lnb_ifd_routes 分网分层提交完整线段及真实弧段，坐标为 nm，逆时针角为正，单位为百万分之一度。缺 PCB、存在违规、尖角、未解释的端点或覆盖不全时不能宣称整板通过。板级审核传入 `inspect_lines: true`，核对 `violations` 和 `line_pairs`。重叠须修复，分支、交叉及 T 形接触须比对 hardware/ifd/adi/review/junctions.csv 和同版铜图。truncated 为真时明细不全。另查圆弧内部、铜宽、回流、过孔、阻抗与回波。
- V1 单槽计算优先调用 MCP 的 lnb_channel，slot 为 1～8 的整数。先列 before_tuning 的失锁静音与 MUXOUT 配置，再按 writes 顺序列出十六进制地址和数据，0x200 最后写。CH4 校核点为 RF 11575 MHz、LO 9600 MHz、IF 1975 MHz。
- 单组预算调用 lnb_budget，先核对 docs/verification.md 中的 scenario 及假设。报告输入损耗、增益档、NF 和 240 MHz 噪声功率，标明计算值。不得把不在模型中的条件套入最相近的情景。
- 衰减使用 lnb_attenuation，db 为 0～31 的整数。锁定状态使用 lnb_lock，status 必须来自用户给出的 0x24D 字节。没有读数就说明未知。工具不接触实物。
- 需要全表或噪声预算时，核对版本后用 ./target/release/plan --run ID，选择新的合规编号，按 stdout 的 manifest.toml 定位输出。MCP 不可用时可从该表读取信道。发现数据冲突时保留原文件并报告。
- 修改算法时同步更新 proofs/LNB.lean、独立 Python 测试和证明索引。运行 python tests/verify.py。分别报告 Lean、Rust、数值回归和实测状态。缺少验证证据时标为未验证，禁止用参考值替代实测值。
- 不因查询、计算或验证操作推送代码、发布版本或写入硬件。
- lnb_v1 的位 2、3 必须为零。仅模拟 USB-C 请求和锁定联锁。lnb_iq 的 nominal_crossing_s 为 adm7170.csv 三路达到 3.2 V 的最晚时刻，不能据此决定实板上电延时。
- 查 V1 热点时从仓库根目录调用 lnb_thermal，scenario=0 查铜线图，1～7 分别查引脚电流、典型、最大功耗、热环境弱散热、低输入、热环境加强散热和 RF 关断。用 hardware/lnb-v1/pcb/V1-review/simulation/heating/summary.json 核对输入散列与边界。先给环境、输入、负载和散热假设，再列启动功率和能量、稳态瓦数、焊盘区板温及峰值坐标。查 coupling.csv 区分自热与互热。禁止用板面温度替代壳温或结温，禁止把底板假设当实装。单独在新 V1_SIM_OUT 运行 tests/simulate_heating.py，tests/test_heating.py 仅复核归档。

- 通电仿真先核对 V1-review/simulation/README.md 的 PCB 散列和模型适用范围。运行 tests/simulate_v1.py 需设置全新的 V1_SIM_OUT 目录。半截面求解电容须先还原为全截面 fF/m，再用 lnb_section。用 lnb_budget 查询噪声情景。分开说明结壳温差、结环境温差、走线与端口回波，严禁把假设的 PSRR 或仿真当实测。
- 1204-17-18.wav 使用 lnb_wav，recording 为 1。先确认文件指纹，按左 + j 右假设解释相对频偏。不能通过文件名推断中心频率、绝对功率或卫星身份。单独运行 tests/check_wav.py 复核，不混入两份宽带回放。
- V1 双路时钟采用 U5 74LVC2G125DP,125。U9 经 R40 供 G1 和 U5。U5.1 接地，U5.6 送 R63 到 PH0，另经 U19 单向缓冲、R21 到 J4.18。U5.7 由 R39 上拉，PC13 低有效，U5.3 送 R11。对照射频开关、外接负载与空载，记录外送边沿与内参影响。旧集成开关对照仅在 simulation/history 归档。V1 用 tests/simulate_heating.py 验证 TPS22918 开关模型和射频关断，不能当实测。

### ADMV4640 冷启动与调谐

lnb_channel 只输出寄存器计划。仅冷启动依次使用 cold_init（Rev.B 第 23 页的 11 对地址和数据）及 after_cold_init（V1 初始 20 dB），每次调谐再执行 before_tuning、writes。保持静音并核对掩码、配置读回、供电与独立锁定观测。不得在热切频时重发复位。tests/test_mcp.py 校验八个槽位的静态写表，tests/test_admv4640.py 对照厂家 IPC 和 V1 连接。跳过 IPC 时不得报告官方对照通过。

- ADI 主卡辅助口先读 hardware/ifd/adi/auxiliary.md。只读 lnb_ifd_aux 接受 profile、half_db、echo、adc、clock、alarm。只接受实际三阶段独立观测或明确标为合成的测试向量。核对 U21 先隔离再转向、开漏读回与 GPO 交叉挑战，重跑 test_ifd_aux.py 和 check_ifd_power.py。不能把辅助使能等同于采集授权。ADC 另六对输出未接。HMC 扩展脚已布线，禁用至电气验证。
- 双输入先读 hardware/ifd/adi/multiband.md、expansion.csv。只读 lnb_ifd_multiband 必填 source 为 J1 或 J4，centers_hz 为 1、2、4 个整 Hz。两源互斥，J1 是 LNB，J4 是本卡外部交流输入，仍需 J2 参考。可选 headers 为 1～8 个 64 字节 SLIF 3 头，rx_word 为两个已帧对齐的 64 位 JESD RX 拍共 16 字节，均用无符号字节数组。按 slif3 核对频表、每带时戳、位序与 headers_checked。没有头或观测时不认定链路连续。先排除同频和镜像，再人工核查预选与带宽。返回比例为分子、分母，切换另起轮次。不得将多带速率写成现有 SLIF 2 数据或授权采集。核对静态 DDC 档位、GT 与 FIFO 位宽。重跑 test_ifd_multiband.py、test_ifd_transport.py、test_ifd_pcb.py 和全仓回归。本地三份录波齐全时再运行 python tests/check_ifd_transport.py。只在独立的 data/derived 子目录里生成派生文件。
- 对照 hardware/ifd/adi/adc.md 核验 U2。只读 lnb_ifd_multiband 的 adc_trace 要同时带 clock_trace，同一个 U5 复位释放时基。每行依次为起止微秒、r 或 w、整型地址和字节。ilas 按物理通道 0、1 各给 14 个配置字节。检查 adc.first_failed_index、first_bad_lane_octet 和 clock_adc_ilas_match。0x05B0 须为 0xFC。禁止用预期值代替观测。0x0004 和 0x1262 原厂取值冲突未解决前禁止据此写板或授予采集。运行 test_ifd_adc.py、test_ifd_adi.py 和 test_ifd_clock.py。
- 先看 hardware/ifd/adi/clock.md 的 U5 约束和 U2 端接。lnb_ifd_multiband 的 clock.steps 依次给出动作、地址、掩码、期望值、最小等待微秒。clock_trace 格式 4 共 139 项， 依次输入起止微秒、操作、地址和实读字节。首行在释放时刻采集 sleep=2，后续三行 cold_write 必须是总线捕获的写入，状态脚地址用 null。sleep 按 F_CLK_WAKE 加两倍 U5.62 记录，须有独立实测。确认全部通道关闭、0x0048 与 0x0052 正确且 PLL1 已关才允许 2→1。等至少 20 µs 后核对 PLL1 仍关，撤静音前复查 0x0003 低六位为 0x2E。拒绝格式 3。按 timing_us 核对持续时间及截止点。另按文档提供 ramp_trace 格式 2 的区间结束微秒、状态字、U5.10 最小和最大微伏、其余八个电源脚合并的最小和最大微伏。每行六列，禁止复制单路观测填充另一路。核对先低后高的 ANA_PG、100 ms 等待和末段 10 ms 电压范围。startup_match 为 null 时证据缺失。不得把全开电流包络当成实耗。禁止拿计划填充实读。trace_ok 为空表示无观测，失败时从 first_failed_index 定位。核对 0x007D、状态脚和扩展口屏蔽后仍不得授予同步采集。运行 test_ifd_clock.py、test_ifd_aux.py 和 tests/check_ifd_power.py。U19 压差损耗不能代替结温。
- ADI 接收卡允许双面机贴，背面有 R102、R103、C96、U24、R104 和 C217。核对 C96 到 U5.10 共用过孔及邻近地孔，只接 U19 的 V3V3_VCO。核对 U8 CH3 的 R38 为 13.2 kΩ，V3V3_CLK 接另八脚和 U13、U14 输入。按 clock.ramp 的 225、2072 mA 分组和 2652966 µA 小计复查，保留未知负载、降额、噪声及热限制。核对 clock.adc_rx 的 SR_ADC 和 SYNCB 两组端接。resistive_gamma_grid 每行依次为假定差分阻抗、端接电阻、反射系数分子和分母，阻值单位 Ω。只用于纯阻模型，不能作为实板 S 参数。重导原生双侧网表、PDF、ERC 和 DRC，用同版 Gerber 运行 tests/check_ifd_power.py，复核飞针和十五个背面锡膏开口。
- 接收卡三路 0.975 V 先核验 TRIM10～12，各为 9760 Ω 和 62 Ω 串联，禁止将名义轨压当作稳压器设定点。用 tests/check_ifd_power.py 和同版 Gerber 做直流及双向阶跃试验。报告上、下限余量，分清模型与实测，不得用 PG 替代 ADC 供电资格。
