# 算法验证与 AI 接口

[V1 冻结清单和放行结论](../hardware/lnb-v1/README.md)由 tests/test_baseline.py 核对文件散列、位号统计、网表、引用及放行阶段。板级接口采用 lnb_v1、v1_replay、v1-clock、V1_SIM_OUT 和 V1_CLOCK_FINE。命名迁移不改变联锁位、热模型方程、频率或 IQ 数值含义。旧调用端需同步更新名称。

## LNB V2 共参考与频率约束

[架构](../hardware/lnb-v2/README.md) · [器件审核](../hardware/lnb-v2/qualification.md)。只读 MCP `lnb_v2` 仅接受整数 slot 1～8。tools/mcp/src/v2.rs 复用 Channel 的频率几何，按 Hz 输出 RF、IF、镜像的低中高三点、本振和参考、候选控制器与时钟。lo_over_ref 是比值，converter_mpn 为空。converter_candidate 与 lna_candidate 只表示优先核实对象。无写操作、无寄存器生成。V1 的 lnb_channel 只适用于其原有器件。

- `v2_bands`、`frequencies` 与 `tuning` 证明八槽的混频与镜像边界。最大 RF 12700 MHz，先转 u64 再换算 Hz，镜像减法没有下溢。
- `v2_clock` 证明分频输入和 240/60/48 MHz 标称值。u64 先乘再除，编译时检查整除。此处未建模晶振容差、附加相噪、USB 枚举或锁定动态。
- `v2_gate` 证明授权高阻经下拉解析为低后的布尔条件。只针对稳定逻辑电平，不能证明模拟瞬态或看门狗有效。tests/test_lnb_v2.py 从引脚表独立核对门级连接和 16 种组合、装配位号、端口与缺证状态。tests/test_mcp.py 用独立分数运算和 IFD 边界检查八槽，并拒绝越界、类型错误和额外字段。

## SpaceLibre-IFD 计算工作点

[接收卡设计](../hardware/ifd/README.md)的 [Rust 只读模型](../tools/mcp/src/ifd.rs)和 [Rust no_std 双模式核心](../firmware/src/ifd.rs)共用 RF 频槽。原图 TI 参考模型 MCP lnb_ifd 接受整数 slot 1～8，lnb_revision 可为字符串 V1 或 V2。旧请求省略该参数时只计算 V1 并保留原响应格式。显式指定时返回 lnb_revision 和 nco_preset，拒绝未知值和多余字段。不能写设备。频率数组顺序为下沿、中点、上沿，test_Hz 只列既有窗口两端。所有 ratio 字段均以 [分子, 分母] 保存。Bps 为字节每秒，bps 为比特每秒，Sps 为样本每秒。stage=design、hardware_run=false 表示未运行硬件。

- `frequencies` 给出 V1 的槽与测试窗映射。`ifd_band` 覆盖整个实频区间的第三奈奎斯特区平移、最近两侧镜像、固定 Fs/4 杂散间隔与理想数字通带余量。
- `ifd_v2_band` 和 `ifd_v2_nco` 覆盖 V2 的 1875～2125 MHz、400～650 MHz 折叠与 525 MHz 下移。两档频率字乘积均小于 2⁶³，按最近整数取值。预置 0、1 分别关联 V1、V2。独立测试分别遍历 2501 个频点并用原厂八个本振点核对 RF 频率。`ifd_wrong_mode` 验证误选时边缘超出保护带以及模拟通带并集。真实滤波器响应和模式切换尚无硬件证据。
- `ifd_nco` 给出正指数下的负移频字及标称残差。通带余量按理想中心计算，使用实际频率时还需扣除残差和偏差。`ifd_clock` 核对采样和多帧时钟比。
- `ifd_transport` 证明四通道编码数据率、主机净载荷、块头预算和 PCIe 编码后上限。`ifd_grid` 核算论文网格的半子载波位置、非整数帧长及名义速率换算，未实现重采样器。
- [独立回归](../tests/test_ifd.py)按冻结网表核对 31 条焊盘记录，遍历八槽，在 2501 个频点以实数采样的折叠关系独立复算。另查重叠反例、交织杂散、帧计数、链路与主机预算。[协议测试](../tests/test_mcp.py)比对八槽输出和拒绝路径。Lean 证明限于上述精确数学关系，不证明器件响应、硬件时延、射频质量、可持续 DMA 或现场帧同步。

## IFD 原理图与铜线转角

[电路回归](../tests/test_ifd_hardware.py)核对[同次采集的图纸及导出](../hardware/ifd/review/README.md)。测试读取嘉立创原生网表、元件属性、焊盘编号、网络和警告归属，在离线 CI 中不启动 EDA。重新导出后才可更新散列。引脚映射通过不代表实体封装方向、阻抗或制造工艺通过。

[钢网筛查](../tools/mcp/src/ifd_stencil.rs)按面积 A、周长 P、有效宽度 W 和厚度 T 核对 A/(PT) > 33/50 与 W/T > 3/2。`ifd_stencil_ratios` 证明正分母下的交叉乘等价，`ifd_stencil_bound` 证明输入范围内各乘积小于 2⁴⁸。`ifd_stencil_step` 证明同一直线上两侧各留 1500 µm 等价于净距至少 3000 µm。`ifd_stencil_neck` 证明平行条带两侧各减 0.75T + 1 µm 后仍有余量时满足宽厚比。独立 [Python 分数回归](../tests/test_mcp.py)检查严格等号和输入界限，[原生封装](../tests/test_ifd_pcb.py)检查两份库，[钢网几何检查](../tests/check_ifd_stencil.py)另需导出 ZIP。多边形内缩回扩、圆弧离散、公差和可制造性不在证明范围内。见[适用边界](../hardware/ifd/adi/stencil.md)。

[接收卡板框与贴装回归](../hardware/ifd/adi/PCB.md#八层板边与孔边复核)从导出 GKO 重建闭合外轮廓，圆弧折线化误差参数 0.0001 mm，内孔单独按圆处理。原生 PCB 检查固定 14 mil 铺铜退距和四个可见的 J3 报错。导出图检查将三孔跨八层的最低筛查值从 0.25 提到 0.35 mm。四个触指的 0.20 mm 单独报为不合格，剩余铜逐层检查 0.30 mm。用旧版铜图作反例。U6 另查两端本地封装标识及三张图层的全部 676 个圆形图元。本次只更改 PCB 参数和独立回归，未更改 Rust 计算或数学规格。

[J3 槽边检查](../tools/mcp/src/ifd_key.rs)固定两指中心距 3000 µm。指宽和槽宽各限 1～3000 µm，槽中心偏移限 ±1500 µm。正值朝第 12 指。左、右净距分别为 (3000 − 槽宽 − 左指宽 + 2 × 偏移) × 500 和 (3000 − 槽宽 − 右指宽 − 2 × 偏移) × 500 nm。widths_in_range 只判宽度，两个距离标志均以较小值判定。所有输出均保持 approved=false。没有测量则输入只代表情景。Lean 的 `ifd_key_nominal`、`ifd_key_limit`、`ifd_key_width_extremes` 分别证明偏移关系、给定中心距和最小宽度下的上界及端点算术。[MCP 回归](../tests/test_mcp.py)用独立边坐标枚举 300 组。板图测试核对原生轮廓，另用 [Gerber 回归](../tests/check_ifd_copper.py)核对实际图层。证明不包含成品尺寸、加工误差分布和电气性能。

[只读几何检查](../tools/mcp/src/ifd_routes.rs)每次输入一个线网在单层的全部线段。segments 为 1～16384 行，每行五个整数 [x0, y0, x1, y1, sweep]，坐标采用右手系，Y 向上，单位 nm，绝对值不超过 2 000 000 000。端点不得相同。圆弧采用有符号圆心角，逆时针为正，单位百万分之一度，绝对值小于 360 000 000，零表示直线。不得将弧离散后检查，也不得拆开相连段规避检查。

- 按精确公共端点分组，反向遍历时圆心角变号。`ifd_tangent` 证明弦向量旋转半角的模长及反向关系。`ifd_straight` 证明直线判据等价于两个出射方向共线且反向。Rust 对两条直线用 i128 点积和行列式，任何折角或原路折返均拒绝。
- 弧线接头用 f64，要求出射切向量点积为负且行列式绝对值乘 10000 不超过负点积。`ifd_arc_join` 证明该界等价于偏角正切绝对值不超过 0.0001 的比值判据。此限只容纳坐标量化。Lean 覆盖实数恒等式，未验证浮点库、EDA 单位转换或电磁模型。
- tips 为独立端点数，smooth_joins 为合格接头数，violations 标明坐标、从 0 起的段号和原因。三段及以上共端点报 branch，必须逐个查铜形。默认仅查共端点。启用 `inspect_lines: true` 时，`line_pairs` 另按整数纳米统计同网同层直线的正长度共线重叠 overlaps、两段内部相交 crossings、仅一端落入另一线内部 tees。两线共端点不重复计数。findings 最多列前 128 对原始段号，truncated 为真时仍返回全量计数。
- 设 r = B − A、s = D − C、q = C − A，分母为 r × s。非平行时，`ifd_intersection` 核对交点参数的行列式关系，`ifd_param_range`、`ifd_param_tip` 核对带符号分母下的区间和端点判定。共线时投影至非恒定坐标，`ifd_project_unique`、`ifd_open_overlap` 核对投影唯一性和正长度交叠。`ifd_det_bound` 给出坐标差不超过 4×10⁹ nm 时行列式的界。证明限于数学规格，未验证 Rust 二进制、圆弧内部、实际线宽、焊盘电流、阻抗、最小半径及回流。
- [ADI 主版板级回归](../tests/test_ifd_pcb.py)对原生板图按网络、铜层提交全部直线和弧线。[协议回归](../tests/test_mcp.py)覆盖顺逆弧、反向排序、双折线、直角、分支、断开端点和容差边界。

## 整机时序与 USB 常电

[lnb_receiver 的输入输出、状态、故障码与硬件边界](receiver.md) · [Rust 控制核心](../firmware/src/receiver.rs) · [Python 回归](../tests/test_receiver.py)。先执行整机检查，再解释局部结果。U7、U2 和 J4.18 共用 G1。U7 运行状态和外部采样时间线各自验证。

[时钟负载回归](../hardware/lnb-v1/pcb/V1-review/simulation/README.md#共参考负载试算)由 ngspice 解算，Python 仅为测试。默认核对工况集合、过阈次数、脉宽、占空比边界和步长收敛。该电路近似不属于 Lean 证明范围。

[时钟判据](../firmware/src/clock.rs)与 `lnb_receiver.clocks` 共用一份掩码。Lean `hse_readback` 证明无粘滞故障且每个寄存器掩码匹配等价于读回检查成立。`hse_startup` 证明顺序启动成功要求各步均成功。`hse_epoch` 证明观测缺失或故障置位时禁止延续接收。`frame_ticks` 用有理数证明 25 MHz 对标称 750 帧每秒的三帧刻度，不假定实际帧到达具有恒定间隔。Python 对每个受约束位单独注错并检查失效锁存。证明不覆盖原厂位定义、真实定时器状态、异步中断或采样机固件。

计时使用 [TIM2 快照](../firmware/src/clock.rs) 和 `lnb_receiver.tim2`。Lean `tim2_wrap` 证明低字全一后加一等于高字进一、低字清零，未涵盖高字溢出。高字溢出时板级程序停机。`tim2_us` 证明整微秒与余数重构原刻度，`tim2_reject` 证明读取两侧高字一致并且没有挂起或失续才接受。Python 跨过 2³² 边界，注入缺行、UIF、错高字、错微秒及非法输入。另用 [ELF 检查](../tests/test_u585.py) 核对 U7 逐脚表、向量、入口、TIM2 IRQ45、Flash 界限与状态地址，不证明中断延迟或上板执行。

|Lean 定理|证明范围|
|---|---|
|`rx_deadline`、`rx_next_epoch`|时间单调时的严格超时和间隔边界，轮次递增及防回绕条件|
|`rx_tune_last`、`rx_readback`|调谐末写和前三个寄存器顺序，逐项回读与全表一致等价|
|`rx_grant`、`rx_revoke`、`rx_stale`|已有供电、锁定和观测判据下，采样许可的必要条件、任一关键条件失败与旧轮次事件拒绝|
|`rx_block`、`rx_status`|采样许可与轮次、相位条件的合取，六位输出标志分解|
|`rx_hold`、`pass_shutdown`|常供逻辑下内部参考关断不影响外送使能，仿真调整管耗散非负及负压差截止|

以上是数学规格。Lean 不核验实际引脚、外部观测真实性或 Rust 二进制。Python 经 MCP 独立核对八槽写表、控制先后、超时、复位、旧事件、失锁和块级连续性。另用 test_heating 检查 RF 关闭时 G1 与 U5 的模拟电压和负载，test_pcb 检查 R40、U5 双使能、U19 缓冲及 R21 至 J4.18 的无分支路径，check_v1_artwork 复核实际 Gerber 接地覆盖和阻焊开窗。不能据此声称没有周跳。

## V1 MHF 7S 接口与顶层馈线

`vertical_shunt` 证明归一化电纳 x 的理想并联端口反射与传输功率和为一。`trace_transmission` 验证无损均匀馈线的传输分母。与 `launch_power` 合用。tests/simulate_v1.py 对照 ABCD 与 scikit-rf，附加电容为假设。Rust 的 lnb_iq 回放采用 2.381 和 6.951 mm 的覆盖馈线，固定 connector_modeled=false。tests/check_v1_replay.py 从截面表独立构造矩阵。本次只改变输入长度和版图绑定，数学模型沿用以上证明。未求解按扣座、盲孔、L2 转接和线束的实际回波。

## V1 上电和散热

在仓库根目录启动只读 MCP。`lnb_thermal` 接受唯一整数参数 `scenario`。0 返回指定 V1 的 947 个节点、947 条边、焊盘映射和板文件 SHA-256。边字段为电源网、节点起止索引、20 °C 电阻 Ω、线宽 µm，过孔线宽置零。1～7 依次为 pin_sum、typical、power_max、hot_still、low_supply、hot_cooled、rf_off。返回归档的 [仿真](../hardware/lnb-v1/pcb/V1-review/simulation/heating/README.md)结果，不启动仿真器。外层是 calculated 响应，内层标记 simulation、hardware_run=false。焊盘区板温、最高网格温度、器件功率和板外环境温度单列。没有器件结温或实测通道。

- `land_spread` 证明假设矩形导体的电阻乘截面积还原电阻率与长度之积。场景 0 的 `land_edges` 给出 41 个零基边索引，代表端点至焊盘或过孔中心的局部等效路径。按宽 128 µm、长不超过 200 µm 复算，额外运行 check_v1_artwork.py 核对正片铜图覆盖。未证明实际电流分布。
- `copper_arc_length` 在弦长等于 2R sin(θ/2)、半角正弦非零的前提下证明弦长乘 θ 再除以 2 sin(θ/2) 等于 Rθ。θ 为圆心角绝对值，单位 rad。场景 0 的 `arc_degrees` 用十进制边索引字符串映射到原生有符号角度，单位度。323 段电源圆弧按弧长求电阻，直线在分支处分段。Python 从 PCB 匹配每段圆弧并用余弦定理复核。证明不覆盖 CAD 坐标量化、浮点误差、局部电流拥挤或高频回波。
- `copper_segment` 和 `copper_series` 对应直线内插和等截面导体分段串联。`copper_loss` 证明电位差做功等于 I²R。`pass_balance` 分开线性调整管、地脚和负载功率，`supply_shares` 证明功率划分守恒，`capacitor_work` 给出理想电容的储能差。
- `heat_pair` 和 `heat_passive` 验证对称热导的内流抵消及耗散非负。`heat_step` 验证隐式欧拉的节点平衡式，邻居贡献并入源项。`heat_split` 验证热源的分配，`heat_reciprocity` 验证两点热网络的双线性对称性，`plate_balance` 验证底板热阻与共同温升的线性反馈解。
- 证明限于实数恒等式。未证明 CAD 提取程序、网格等效导热精度、供应商动态或实物散热。独立回归 tests/test_heating.py 核对输入散列、网连通、铜阻、功率、热量、互热贡献与 MCP 场景。tests/simulate_heating.py 为可选的 ngspice 和数值热网络试验，必须单独运行。常规 verify 不重新求解。

## V1 锁定、时间与载波连续性

lnb_channel 的 before_tuning 按 ADMV4640 Rev B 表 14、29 设置 0x103=1、0x24E=1，保留 0x214 默认，之后执行 writes，0x200 最后写。读回配置后才能声明有效。切频、重启、控制权切换前静音并更新 epoch，清除上次资格。失锁沿须锁存，缺读数或漏观测立即作废。LockGate 连续两次同一 epoch 合格才允许 Receiver::service 采用锁定状态，仍受电源互锁约束。两次为工程防抖策略，不保证锁定时间。未接入实物 SPI、中断或采样机。实际重锁时间应从 0x200 写入至重新合格用同一时基测量，USB 到达时间不能代替硬件时间。

只读 lnb_continuity 接收 blocks，1～128 行，每行九项，按顺序为首样本序号 u64、非零样本数 u32、独立硬件时间戳 u64（单位为一个采样周期）、配置代号 u64、0x24D 字节或 null、标志 0～15、块首累计载波相位 i64、相邻块首之间独立预测的相位增量 i64、总误差界 u32。后三项单位均为微周。标志位 0～3 分别为 MUXOUT 高、配置已读回、区间无失锁或漏观测、相位与预测可信。无硬件同步记录时不得把标志补为真。接收端应从连续跟踪环提供累计相位及独立的频率积分预测，误差包含两次相位测量及模型误差。每次调用独立初始化。

- `lock_pair` 证明前次同代合格和本次四个锁定条件的合取。电源和载波有效性另判。Invalid 不连接，Acquire 只建锚点。
- `sample_progress` 证明两个计数同增正数后保持时间偏移。溢出作废，漏样、重叠、倒序或时间戳不符返回 Gap，当前块仅作新锚点。
- `carrier_unique` 证明累计相位差减预测后的残差在小于半周的误差界内至多对应一个整数，并证明向下取整公式。无解或界过宽返回 Uncertain。非零整数返回 Slip 候选，断段并要求重新捕获。仅 Track 可连接前块。绝不写回原始 IQ。只有包裹相位时无法分辨整周，不能凭锁定位证明载波连续。

Python 合成向量覆盖丢样、倒序、时间偏移、失锁、切频、误差边界及正负整周。CH4、CH6 和 WAV 没有配套的 V1 同步锁定记录，无法据此统计真实周跳率。

### 历史规格

`isolation_budget`、`guard_error`、`guard_ready`、`guard_latch`、`trip_headroom`、`window_trip`、`screened_rails`、`active_set_window`、`set_range`、`ax33_window`、`window_ratio_infeasible`、`shunt_threshold` 保留此前电路的数学证明。当前 V1 已移除模拟监控、故障锁存、泄放及对应工具，这些结论不能用于当前板。
- `lnb_iq` 的 result.v1_replay.nonlinear 将每次录波的对照与组合干扰分别输入两级无记忆模型。设 u=P/P1、r=P1/IP3、c=1−10^(−1/20)，均为线性量。相对幅度为 1−ru+(r−c)u²，超出 u=1 不外推。`compression_endpoints` 验证小信号和 1 dB 端点，`compression_cubic` 验证三次项系数，`im3_terms` 验证双音三次项基波与互调系数。输出能量复用 mixer_energy，频谱由 NumPy FFT 独立验证。规格限定于数学模型，不能保证硬件特性。

### V1 录波压力回归

MCP `lnb_iq` 的 `result.v1_replay` 对 CH4 和 CH6 执行相同的离线压力测试。以 `line_det` 和 `cascade_det` 为基础，`launch_power` 给出归一化 ABCD 矩阵行列式为一时的理想端接功率传输范围。`replay_difference` 证明同权复频点的差分能量公式，`replay_normalization` 证明共同非零 RMS 缩放在功率比中抵消。`replay_sweep` 检查单个扫频周期内部相位差分，`replay_noise` 仅证明同余状态的范围，不承诺独立性或高斯分布。相位旋转、频移和通带复用 `mixer_energy`、`mixer_phase`、`passband`。证明不包含浮点误差、模拟器精度、录波身份或有源硬件。独立 NumPy 用矩阵连乘和逐块 FFT 重算两份完整录波的九组输出与差分。详见 [V1 回放记录](../hardware/lnb-v1/pcb/V1-review/replay.md)。

射频端接对照复用 MCP 的 `lnb_section` 截面结果。`line_det` 在特性阻抗非零且正弦、余弦满足平方和为一时证明理想线段 ABCD 行列式为一。`cascade_det` 证明两段级联的行列式乘法关系，非对角项均提取虚数单位。测试用 scikit-rf 的 S 参数级联独立复核并检查无损性。此代数性质不能证明实际接头的阻抗匹配。原理图回归另检查射频、时钟与上拉支路的十二对端点之间存在实际导线路径。

`replay_ready` 证明三个有限实数越阈时间的最大值不晚于 t 等价于三路各自都不晚于 t。`lnb_iq` 读取 adm7170.csv 标称行的 t_vco、t_rx、t_cp，Python 独立复算。该判据仅用于离线录波。

## V1 仿真

`section_impedance` 验证真空与介质截面单位长度电容均为正时准 TEM 阻抗平方及有效介电常数的代数恒等式。Rust `lnb_section` 输入全截面真空和介质电容，单位 fF/m，整数 1 ≤ vacuum_ff_m ≤ loaded_ff_m ≤ 10000000。输出 z_ohm、eps_eff。测试使用电容和相速度交叉核对。证明不涵盖场边界、数值求解器、有限元离散或实物。ngspice、scikit-fem、scikit-rf 是独立工程测试依赖，未在产品内实现这些求解器。噪声使用既有 `friis` 和 lnb_budget。另见[仿真记录](../hardware/lnb-v1/pcb/V1-review/simulation/README.md)。

## V1 本地联锁

`lnb_v1` 按低位到高位接收 OUT1、OUT2、保留零、保留零、EXT_SEL、请求、已配置、锁定。`v1_interlock` 用 BitVec 8 验证掩码。OUT1 低、请求有效、两个保留位为零时允许 RF_REQ。本地控制且配置完成允许 ON，再有锁定才解除静音。Python 枚举全部 256 种输入。无电压回读，配置位须由上层在电源稳定并完成初始化后提供。外控端须自行保证时序。

## 证明边界

[Lean 源码](../proofs/LNB.lean) 对应 [固件核心](../firmware/src/lib.rs) 和 [规划工具](../tools/plan/src/main.rs)。Lean 和 mathlib 固定为 4.19.0 对应版本，依赖提交见 proofs/lake-manifest.json。以下是规格索引，验证结果以对应提交的检查日志为准。

|Rust 计算|Lean 定理|前提和结论|
|---|---|---|
|Channel、midpoint_mhz、lo_mhz、divider、tuning_writes|`tuning`|输入 1～8，PFD 25 MHz，验证 LO 范围、整除、N 分频高低字节与频槽上限|
|plan 的 RF、IF、镜像与测试点|`frequencies`|每槽宽 250 MHz，频槽两端、中间有效带边缘及镜像均映射到指定 IF|
|attenuation_code|`attenuation`|0～31 dB 内反向编码可逆|
|locked|`lock_bit`|对全部 8 位读数，位掩码等价于取低位|
|budget 的五级级联|`friis`|正线性增益与损耗下，逐级递推等于独立展开式。无源级噪声因子等于损耗|
|功率比与 dB|`db_roundtrip`、`db_of_product`|用实数指数定义线性倍率，验证分贝逆变换和正数乘积的对数加法|
|240 MHz 积分热噪声|`noise_power`|正的谱密度、噪声带宽、噪声因子与增益的乘积转换成 dB 和|

定理证明的是显式数学模型。Python 调用 Rust 进程检查全部支持的离散输入和六组预算，精度以 [质量规范](quality.md) 为准。尚无 Rust 到 Lean 的机器级等价证明、通用浮点误差界或实物 RF 性能保证。寄存器地址、时序与器件典型值属于外部输入，须另查手册和实测。MCP 仅封装现有函数。文件 I/O、JSON 协议与版本流程由软件测试覆盖。

## 重现

### IQ 数学模型

|定理|覆盖范围|
|---|---|
|`iq_pair`、`shift_index`|I/Q 分量配对索引、4096 点移频排列的可逆性与瀑布列边界|
|`fft_split`、`hann_nonnegative`|复数 DFT 偶奇拆分等式与余弦在 [−1,1] 时的窗值范围|
|`psd_integral`、`waterfall_average`|以 Parseval 等式为前提验证归一化，证明两块按窗能量合并的恒等式。回放另检验 Parseval 数值误差|
|`power_bounds`、`peak_interval`|两侧舍弃功率各不超过 0.5% 时的保留功率下界，以及频偏候选搜索边界|
|`mixer_energy`、`mixer_phase`|单位旋转能量守恒、有参考相位差乘积的展开|
|`passband`、`doppler_residual`|理想接收窗的坐标等价与已知参考和振荡器偏置时的频移残差|

这里只验证数学性质，未证明 rustfft、相位解缠、峰的物理身份或实际多普勒可辨识性。参见 [IQ 验证协议](iq.md)。

安装 Rust、Python 3.11+、Git、elan，准备 thumbv6m-none-eabi 兼容目标和 V1 的 thumbv8m.main-none-eabihf 目标。首次在 proofs 目录运行以下命令获取所需 mathlib 编译缓存。

```text
lake exe cache get Mathlib.Analysis.SpecialFunctions.Log.Basic Mathlib.Tactic.FieldSimp Mathlib.Tactic.Ring
lake env lean -DwarningAsError=true LNB.lean
```

回到仓库根目录执行 `python tests/verify.py`。验证失败、缺少 Lean 工具或 mathlib 缓存时不得报告全部通过。禁止用占位证明、新公理或修改期望值掩盖失败。新增算法时先写前提、单位、不变量、独立反例和定理，再更新本表与测试。

## MCP 与 Skill

运行 `cargo build --locked --release --features mcp --bin lnb-mcp`。在 MCP 客户端配置本地 stdio 服务，command 指向构建产物的绝对路径，Windows 示例为 `D:\spacelibre-LNB\target\release\lnb-mcp.exe`。无参数，无需访问令牌。客户端按 [MCP 2025-06-18](https://modelcontextprotocol.io/specification/2025-06-18/server/tools) 进行初始化、发送 initialized 通知、列举并调用工具。标准输出只包含逐行 JSON-RPC。

|工具|arguments|返回的 result|
|---|---|---|
|lnb_ifd_stencil|{"area_um2":60000,"perimeter_um":1000,"width_um":200,"foil_um":80}|单开口计算，面积、周长、宽度为正整数且不大于 4294967295，厚度 1～1000 µm。返回两组分子分母和严格判定，生产许可恒为假。|
|lnb_ifd_key|{"left_um":700,"right_um":700,"slot_um":1900,"offset_um":0}|J3 槽两侧直边净距，输入单位 µm，正偏移向 12 号指。输出带符号 nm，负值表示重叠。只检查指定位置的几何量。|
|lnb_ifd_routes|{"inspect_lines":true,"segments":[[0,0,100000,0,0],[100000,0,200000,100000,90000000]]}|单网单层公共端点几何检查，示例为相切四分之一圆弧|
|lnb_v2|{"slot":4}|V2 中频 2000 MHz，科塔目录候选及八槽计算|
|lnb_sdr|{"variant":"ADI","lnb_revision":"V1","slot":4}|ADI 主版，两路 JESD204B、片内 DDC、格式 2。支持 headers，拒绝 raw_words。省略 variant 沿用 CN。|
|lnb_sdr|{"lnb_revision":"V1","slot":4}|两参数必填，国产八路目标、定点下变频、SLIF 2 与传输预算。只读计算，不访问设备|
|lnb_ifd|{"slot":4,"lnb_revision":"V2"}|V2 预置 1。V1 为预置 0。输出接收卡频带、采样、NCO 残差、论文网格与 PCIe 预算，均为计算值|
|lnb_channel|{"slot":4}|频槽、RF/LO/IF（MHz）、分频值和按顺序排列的十进制 [地址, 数据]|
|lnb_attenuation|{"db":20}|db 和 0x300 的 code|
|lnb_lock|{"status":1}|输入字节与 locked 布尔值|
|lnb_iq|{"slot":6}|仅 4 或 6。特例返回 kind=derived、录波分析摘要、候选峰和受控注入结果。工作目录必须为仓库根目录。原始文件缺失或校验失败时返回 isError，绝不写文件。|
|lnb_receiver|[完整输入](receiver.md)，必填 limits_us 与 steps，接收还需 clocks 与 tim2 观测|每次从关闭状态开始，返回逻辑观测和总线替身的逐步记录。无实物输入输出。|
|lnb_v1|{"flags":0}|0～255，返回 V1 本地联锁计算值。位序及使用限制见上文。|
|lnb_section|{"vacuum_ff_m":38614,"loaded_ff_m":111706}|3313 无阻焊截面模型输入，非实测。|
|lnb_budget|{"scenario":3}|[共享预算模型](../tools/model/src/budget.rs)的六组计算情景。1/2、3/4、5/6 的输入损耗分别是 0.2、0.4、0.7 dB，奇数档芯片增益 21 dB，偶数档 27 dB。保留浮点精度，CSV 显示两位小数|

先检查 isError，再解析 content[0].text 中的 JSON，核对 version 和 kind（录波为 derived，其他为 calculated）。输入必须为规定范围内的单个整数，附加字段被拒绝。服务不会读取仪器、修改硬件或推送仓库。仓库自带 [spacelibre-lnb Skill](../.agents/skills/spacelibre-lnb/SKILL.md)，需由支持项目 Skill 的客户端加载。

### 用户 WAV 录波

`wav_tone_power` 和 `wav_image_power` 分别证明单音及共轭镜像的功率展开式，`mixer_energy` 给出单位复旋转的能量不变性。使用现有 FFT、周期 Hann 和 PSD 积分规格。`tests/check_wav.py` 以 Python wave 和 NumPy 独立读帧、验证频谱、时域矩和全部注入结果，按 [复核说明](iq.md) 执行。仅接受已登记的本地文件。

### ADMV4640 冷启动与调谐

lnb_channel 只输出寄存器计划。仅冷启动依次使用 cold_init（Rev.B 第 23 页的 11 对地址和数据）及 after_cold_init（V1 初始 20 dB），每次调谐再执行 before_tuning、writes。保持静音并核对掩码、配置读回、供电与独立锁定观测。不得在热切频时重发复位。tests/test_mcp.py 校验八个槽位的静态写表，tests/test_admv4640.py 对照厂家 IPC 和 V1 连接。跳过 IPC 时不得报告官方对照通过。

## V1 全装文件与独立铜图验证

[HDI 全装 询价包](../hardware/lnb-v1/fabrication/V1/README.md)对应 126 个实装位号。默认回归核对 BOM、CPL、PCB、原理图、钻孔文件与散列。工厂表按导出的 Mid 坐标，板内装配表按 Ref 坐标。MHF 7S 版 J1、J2 的 Mid 与 Ref 重合，均以插合中心为基准，坐标分别为 (31.25, 41.04)、(44.45, 23.251) mm。客户无后续补装工序。

额外运行 `python tests/check_v1_artwork.py`，依赖 pypdf、gerbonara、Shapely 2 和 SciPy。脚本调用 `check_v1_copper.py` 检查本版正片铜层。曲线离散容差 0.001 mm，先在未扣除钻孔的铜图上求连通区，再按 470 个机械镀孔和 4 个镀槽中心连通四层，仅将 4 个激光孔连通 L1 与 L2。核对 483 个编号触点、环形地、信号岛、钢网及阻焊图形。该脚本检查二维拓扑，不证明生产公差或回流电感。

对比单页 PDF 的独立文本对象与 126 个 BOM 位号，核对正面文字位置是否有 Gerber 笔画，分别计算两面丝印到开窗轮廓、开窗外接矩形的距离。Gerber 笔画抽查不能识别字符内容。默认回归还比对源工程的 G1、接口、按键和背面参数行，检查 [V1-drc.json](../hardware/lnb-v1/pcb/V1-review/V1-drc.json) 中的图纸指纹。改图后须重新导出和目视复核，不能单独更新指纹。最终生产需板厂独立 CAM 复核。

V1 的 Rust 回放沿用 ABCD 规格与 mathlib 证明，仅计L1 覆阻焊主线。端口额外并联电容仅作敏感性扫描，不能用均匀主线的结果代替。MCP lnb_section、lnb_iq 以及独立 NumPy 回放使用同一版输入，功率比不代表板上实测。仿真条件见[记录](../hardware/lnb-v1/pcb/V1-review/simulation/README.md)。

## ADI 主版验证

[原生 PCB](../hardware/ifd/adi/SpaceLibre-IFD-ADI/pcb/PCB1.epcb2) 与单页原理图位于同一工程。运行 `python -m unittest discover -s tests -p "test_ifd_*.py"`，由 Python 核对两个嘉立创导出、逐个实体焊盘、双面金手指、盲孔、铺铜及原生图元。0.0.28 复用 `copper_arc_length` 及上文 IFD 的切向规格和 Rust MCP，没有新增产品算法。每对按铜线中心累计，跨耦合电容分段合计，不包含焊盘、器件、孔桶和封装内部。0.05 mm 是本项目几何回归上限，不代表电气时延公差。

532 组检查记录 46 个共端点分支、15 对直线内部相交和 60 对 T 形接触，逐项比对[汇合位置表](../hardware/ifd/adi/review/junctions.csv)和导出铜图。325069 对同网同层直线无正长度共线重叠。任何新分支或折角都要复核。此回归不放行整板。另查看[未豁免的 DRC](../hardware/ifd/adi/review/pcb-drc.json) 和[板图说明](../hardware/ifd/adi/PCB.md)。

### ADI 主版启动和电源

#### 单轮诊断联检

[Rust 状态机](../firmware/src/ifd_session.rs)、[只读 MCP](../tools/mcp/src/ifd_session.rs)、[独立回归](../tests/test_ifd_session.py)共同检查一轮诊断。入口为 `lnb_ifd_session`。每次调用从关闭态开始，输入包含 slot 1～8、lnb_revision 为 V1 或 V2、非零 u64 epoch、非零 u64 timeout_ticks，以及 1～256 条 steps。示例仅是合成测试，未指向板卡。

```json
{
  "slot": 4, "lnb_revision": "V1", "epoch": 9, "timeout_ticks": 10,
  "steps": [
    {"tick": 0, "word": 3, "health": 15, "header": null},
    {"tick": 1, "word": 7, "health": 15, "header": null},
    {"tick": 2, "word": 15, "health": 15, "header": null},
    {"tick": 3, "word": 31, "health": 15, "header": null},
    {"tick": 4, "word": 63, "health": 15, "header": null},
    {"tick": 5, "word": 255, "health": 255, "header": null},
    {"tick": 6, "word": 255, "health": 191, "header": null}
  ]
}
```

- tick 是独立监控时钟的严格递增 u64 计数。与 ADC 时间戳分开。word 为 0～511，定义见[启动表](../hardware/ifd/adi/fpga/README.md)。发出配置时，时钟、ADC、链路对应的完成标志须先清零。不得用上轮的高电平通过本轮。超时从请求开始，只有阶段推进或通过完整块头检查才刷新。达到期限即超时。该接口仅在提供下一条观测时检查，不能代替独立硬件看门狗。
- health 位 0～7 依次为复位已解除、PCIe 就绪、主机功率许可、热状态合格、LO 合格、采样时钟合格、跟踪连续、DMA 有空间。请求和运行期间要求低四位，进入和保持诊断传输以及从传输退出时要求全部八位。未知位必须清零，绝不补正常值。
- header 必填，取 null 表示此步无完成块，或传 [SLIF 2](../hardware/ifd/sdr/interface.md) 64 字节数组。仅接受前后相位都为 6 的 ADI 诊断块，核对预置、槽、轮次和连续性。J4.20 未接，拒收同步声明。主动停机后同次调用禁止再启动。跨调用唯一 epoch 由调用方维护。
- 返回 trace、首个故障 first_fault 和已通过的块头数 valid_header_count。示例 trace 为 [25,26,43,76,141,270,535]，故障下标 6，原因为 continuity。故障保持 535，后续块无效。参数格式错误返回 -32602。只核查观测，不校验载荷、操作硬件、授权采样或放行生产。

Lean 中 `session_pending` 和 `session_deadline` 证明零相位等待仍计时及超时边界，`session_latch` 证明故障锁存，`session_issue` 证明发起配置时确认位必须低。`session_grant` 对已通过身份、诊断与故障检查的输入证明连续相位准入条件。`session_adi_block` 证明 ADI 计数增量和块间无重叠。`session_transport` 和 `session_fifo_step` 证明速率、容量界和单步队列守恒。未对 Rust 编译结果、硬件亚稳态、预测器精度或 DMA 实际服务延迟作证明。

#### 原始启动控制及电源模型

[启动规格](../hardware/ifd/adi/fpga/README.md)对应 Rust 的 ifd_boot、只读 MCP lnb_ifd_boot 和 [Python 独立状态表](../tests/test_ifd_boot.py)。`boot_address` 证明地址范围和拆分。`boot_range`、`boot_encoding` 证明相位闭合、输出宽度和关键位定义。`boot_fault`、`boot_sticky` 证明故障优先和保持。`boot_transfer` 给出下一拍诊断采集的充要条件。逐一核对全部 4096 个地址以及拒绝输入和掉锁路径。未证明物理信号可信、异步复位、时序、IP 或编译器行为。

电源测试复用 `copper_segment`、`copper_loss` 等规格。`grid_kcl` 证明无源电阻支路电流守恒、耗散恒等式与非负性。`grid_limit` 证明正负载时的直流压降判据。[独立离线检查](../hardware/ifd/adi/startup.md)使用 ngspice 和 SciPy。网格误差、器件公差全集和厂商模型有效性不在证明内。原始资料缺失时不可生成替代测量。

[主版](../hardware/ifd/adi/README.md) · [调谐与速率](../firmware/src/ifd_adi.rs) · [引脚回归](../tests/test_ifd_adi.py) · [时基与协议](../tests/test_sdr.py)

- `adi_sideband`、`adi_bands` 核实采样相位等价与频带几何。在 2950 MS/s 下保留负频谱，使用 AD9699 图 83 的混频符号。独立扫频检查 V1、V2 各八个预置及侧带方向。
- `adi_tuning` 检查两个 48 位调谐字的舍入和残差。`adi_link` 核对抽取、串行链路、参考和多帧关系。`adi_ticks` 核对格式 2 的原始时间增量。回归拒绝跨格式拼接，MCP 区分 ADI 和 CN。器件内部延迟、时钟相噪和确定性均需验证。
- `adi_pll_order` 对正的角频率平方 x 证明开环模平方与 1 之差的分子除以 x 严格递减。`adi_pll_nominal` 验证标称根夹在 443000 与 444000 rad/s。Rust 逐角点检查括区并二分，Python 直接用并联复阻抗另算。该近似模型不含内部极点、延迟或杂散，不证明物理环路稳定性。
- [本地录波测试](../tests/check_sdr_recordings.py)分开列出 ADI 理想数字掩模和国产定点计算。ADC 内部滤波、抖动、压缩和模拟阻塞能力未建模。单页电路比对原生网表、焊盘号、关键器件、引脚表与真实警告，无上电或量产结论。

## SDR 数字接收与记录

以下八路、59 相位与 193 抽头仅适用于国产备选。

[系统](../hardware/ifd/sdr/README.md) · [接口](../hardware/ifd/sdr/interface.md) · [独立测试](../tests/test_sdr.py) · [Rust 实现](../tools/sdr/src/ddc.rs) · [no_std 解析器](../firmware/src/sdr.rs) · [数学规格](../proofs/LNB.lean)

|规格|结论与检查边界|
|---|---|
|`sdr_mixer`、`sdr_period`、`sdr_modes`|两档采样折叠与频移，59 项相位递推及周期，时钟、并行度和八路 8b/10b 速率等式。原厂工作模式须另证。|
|`sdr_alias`|在每个整数采样点，2400 与 2025 MHz 相位周数互为相反数加整数。实余弦发生混叠。|
|`sdr_fold`、`sdr_dc`、`sdr_accum`|对称抽头折叠、中心归一化、给定系数绝对值和与混频幅值上界时的整数累加界。系数通过独立三角函数构造和逐项比较核定。|
|`sdr_round`、`sdr_flag`、`sdr_clip`、`sdr_pack`|两种定点缩放绝对误差界、193 点影响窗口、饱和区间及低位标志可分离性。直接卷积与环形缓存逐字节对照。|
|`sdr_centers`、`sdr_fifo`、`sdr_consecutive`|有效中心、抽取、块长度、环容量、带头流量、半小时空间及相邻块时间步进。回绕、缺块和失锁由独立负例验证。|

Lean 证明给定前提下的数学关系。未形式化证明 Rust 编译产物、浮点三角库、频响全域、RTL、硬件时序及驱动。量化频点与 CH4/CH6 试验使用[独立本地脚本](../tests/check_sdr_recordings.py)，见[回放范围](../hardware/ifd/sdr/validation.md)。MCP lnb_sdr 可选 raw_words（193～1024 个规范化 u16），输出 offline_iqw_u16。可选 headers（1～8 个各 64 字节的 u8 数组），核头、版本、槽和相邻步进，返回 valid_header_count。两个检查互相独立，不检查对应载荷。拒绝文件路径和远程写入。

## ADI 芯片辅助接口

[引脚、模式与输入字段](../hardware/ifd/adi/auxiliary.md)对应 Rust ifd_aux、只读 MCP `lnb_ifd_aux` 和 tests/test_ifd_aux.py。Lean `aux_gain` 证明六位衰减互补编码范围及回读等价性。`aux_polarity` 和 `aux_stuck` 证明两根线的交叉挑战编码和固定电平排除。`aux_direction` 验证可选配置内读写掩码均小于 16 且互斥。`aux_inhibit` 给出任一资格缺失时禁止使能的条件。这些规格不涵盖 FPGA 实例化、时延、寄存器总线真实性或模拟裕量。Python 分别核验网表、全部 64×64 组指令和回读、6 种模式、256 个告警字及单比特故障。

## ADI 接收卡输入选择与数字下变频

[两路输入与扩展](../hardware/ifd/adi/multiband.md)对应 no_std Rust ifd_multiband、只读 MCP `lnb_ifd_multiband` 和 tests/test_ifd_multiband.py。Lean `bank_ftw` 证明整数 Hz 在两个奈奎斯特区内的 48 位编码范围及半步舍入误差界。`bank_alias` 证明实输入折叠后的同频关系等价于相等或互为镜像。`bank_transport` 核对三组抽取、两条串行链路的帧容量、位速率界、参考分频、SYSREF 分频范围和净载荷小于 2 GB/s。

独立 Python 使用有理数回算速率和调谐字。另对一组包含四个合成实音的样本用复数混频，分别检查 ±5、±10、±15、±20 MHz 两侧的谱线。两份原生网表及 test_ifd_pcb.py 交叉核对选择极性、扩展端点、线长、过孔和层号。证明不包含模拟滤波、混叠带宽、JESD 链路训练、FPGA 硬件或实测。

## ADI 多带解帧与时间连续性

[接口和位序](../hardware/ifd/sdr/interface.md#slif-3-多子带诊断)对应 [no_std 实现](../firmware/src/ifd_transport.rs)、[主机程序](../tools/sdr/src/transport.rs)和 [独立测试](../tests/test_ifd_transport.py)。只读 MCP `lnb_ifd_multiband` 沿用 source 和 centers_hz，新增可选 rx_word 和 headers。无输入头时 headers_checked 为零，不能视为通过。每个 16 B 字覆盖四对复数，指标按每带向量编号。

- Lean `transport_bytes` 在三个模式逐字节证明主机与两路 RX 的正反映射互逆且不越界。依据为理想对齐、已解扰的 8b/10b 数据。独立测试用大端 JESD 分帧再按 lane 打包，核对 Rust、Tcl 重排字符串、CLI 和 MCP。另查板图及原理图上 U2 至 C70～C73 至 U6 四线方向。
- `transport_budget` 核对帧数、块长、LMFC 边界、tick 增量和含头吞吐。四带先扩位后跨域，预留每块四拍提交时间，理想读端负载小于一半。`transport_time` 证明相邻块向量和时刻连续、末点严格早于下一块。`transport_extract` 证明单带索引在块内且可唯一分解为向量号与带号。拒收错误身份、回绕、失锁、错误采样间距、重复或缺失块、残块和未经授权的同步声明。
- Tcl 测试只调用参数、约束、字节表与端口连线过程，用记录器代替 Vivado 引脚命令。映射证明与模型不覆盖 CDC 电路、采样群延迟、物理对齐、字节滑移、热稳态、设备实现或落盘速度。
- 保持 V1 天线至 J2 和 25 MHz 共参考、J4.20 断开、供电及故障联锁、U7 调谐权、接收卡两路模拟选择和 PCB 回流不变。四带的时钟、缓冲及吞吐会改变资源和功耗，须重验 FPGA 功耗、时序、热余量和眼图。停钟、切源、缺块、失锁都须重捕获，连续的文件头不等于无周跳。

## HMC7044B 上电及回读

[接收卡时钟](../hardware/ifd/adi/clock.md)由 no_std 的 ifd_clock 生成，MCP `lnb_ifd_multiband` 可回放有序观测。`clock_mode` 核对三档分频、LMFC 整数关系、定时器上限和六周期的最小整数微秒等待。`clock_interval` 说明排除时间回退后，差值比较与等待到期等价。`clock_alarm` 穷举字节，核对 0x17 掩码的四个条件，亦用于 `lnb_ifd_aux`。`clock_trace` 证明任一失败项排除整串通过。`clock_step_drop` 证明指定电流和电阻区间的直流压降与标称损耗界。证明不覆盖物理寄存器、时钟漂移、射频波形及 LDO 动态。

tests/test_ifd_clock.py 独立列出三档寄存器、双状态脚、时间和地址要求，逐位翻转受检字段，读取原理图及 XDC。tests/test_ifd_aux.py 对照全部告警字。另运行 python tests/check_ifd_power.py，用原生网表匹配 LDO 输入并扫描两个假设峰值。合成向量和理想电路均不作为板测证据。

[接收卡双轨供电](../hardware/ifd/adi/clock.md#分轨评审)由 `clk_split_budget` 证明分组、合计和未分配电流与附加负载、降额的等价约束。`clk_split_set` 证明在理想分压、源误差不超过 ±3% 且总正向压降 0～109 mV 的条件下，直流落在允许区间。条件本身需要实际验证。`clk_split_interval` 核对两路有序且都在窗内的充要条件，`clk_split_hold` 证明任一路达标后回落就拒绝。test_ifd_clock 独立互换快慢轨、注入单路故障并拒绝旧四列输入。check_ifd_copper 检查 L5 三个独立电源铜区，check_ifd_dc 做指定电流的正向阻网筛查，check_ifd_power 独立核对压差损耗和阶跃。上述证明不涵盖 Gerber 解析器、稀疏矩阵求解器、ngspice、实物容差或热设计。

[时钟供电与复位](../hardware/ifd/adi/clock.md#时钟供电与复位)对应 Rust `ifd_clock`、MCP `lnb_ifd_multiband` 的 ramp_trace 和格式 4 的 clock_trace。Lean `clk_set_range` 核对 SET 电压、时间常数及分压端点。`clk_decay` 证明 100 ms 后指定模型剩余比例不大于八分之一，`clk_tail` 将此界应用于 U5 引脚电压。`clk_rail_gate` 核对非回退时间的等待与截止期，`clk_ramp_fault` 核对 PG 拉高后的完整资格字。`clk_spi_guard` 给出事务最小持续时间的必要条件，`clk_pair_gate` 核对分组开关、最短事务与全开电流总和。`clk_charge_deficit` 核对理想电容放电压力边界。`clk_combined_gate` 证明电源与时钟采集组合均通过时才报告一致。`clk_vco_placement` 核对 C96 投影与线长。`clk_wake_input` 和 `clk_wake_pull` 在给定电源角点与附加漏电预算下验证 U24 两侧电平余量。`clk_wake_code` 核验两种合法的独立电平观测，`clk_wake_sequence` 核验 20 µs 等待和 14 个通道基址的上界及唯一性。Python 独立构造每一步掩码、次序、时限和故障注入，覆盖旧观测缺项与错误极性。`clk_pll1_quiet` 核验 0x0003 在唤醒前后、选择 PLL2 和撤静音前四个观测点的 PLL1 禁用位及最终 PLL2 和 VCO 选择。旧格式、缺失读回或任一点错误均须拒绝。证明不包括总线控制器或器件物理行为。

[配置与空脚](../hardware/ifd/adi/fpga/pins.md)对应 `cfg_pull_load`。按给定 1.89 V 上限、两次独立 1% 阻值下界，四支外部上拉全低时电流合计小于 2.428 mA。tests/check_ifd_power.py 独立计算并核对 24 个释放模型。tests/check_ifd_package.py 从原厂 ZIP 比较 676 球，tests/test_ifd_adi.py、tests/test_ifd_boot.py 和 tests/test_ifd_pcb.py 对照空脚位置、模式、封装及接地路径，tests/check_ifd_copper.py 以实际导出核验 12 个 RX 球和两个温度二极管球的 L2 连接。

tests/test_ifd_clock.py 核对时间边界、操作、状态变化及两端点的各 256 种状态字。tests/test_ifd_adc.py 联检两个中频与 J4。tests/test_ifd_pcb.py 和 tests/check_ifd_copper.py 分别从原生焊盘、成品铜图核对 C96、背面丝印和钢网。tests/check_ifd_power.py 从网表验证元件值，独立比较 16 组 RC 仿真与指数函数及三组理想电容放电。不能把合成序列作为实测输入。

## AD9699 冷启动与同步

[U2 寄存器与时序依据](../hardware/ifd/adi/adc.md)对应 [no_std 实现](../firmware/src/ifd_adc.rs)。只读 MCP `lnb_ifd_multiband` 用同一时间轴的 clock_trace 和 adc_trace 检查 U5、U2 的先后，ilas 单独输入按物理通道排列的两组 14 字节。未提供的观测不能判为通过。

Lean `adc_lane_mask` 核对八条输出中六条掉电。`adc_multiframe` 核对三个模式的串行速率范围、LMFC 和等待两个 SYSREF 周期的整数微秒上界。`adc_ddc_byte` 限定四路 NCO 地址和移位。`adc_ilas_checksum` 证明各字段之和为 63 + 4 × 子带数 + 通道号且不溢出。`adc_capture_window` 穷举表 35 的允许编码。`adc_time_guard` 证明先排除时间倒退再相减的判据。`adc_event_count` 证明逐项匹配必须等长。`adc_trace_gate` 核对三项观测的全部 27 种组合，三项通过才能报告一致。数学规格不证明 Rust 实现、寄存器表或真实器件行为。

[独立 Python 回归](../tests/test_ifd_adc.py)从频率、有理数和字段表生成合成序列，检查两个中频、三种带数、时间与内容突变、256 个捕获字、ILAS 的 224 个单比特错误和网表。厂商的 0x0004、0x1262 取值有冲突。测试不涉及实际 SPI、冷启动、时钟偏差、跨域传输或运行许可。

## U2 差分端接

[端接与回流](../hardware/ifd/adi/clock.md)对应 ifd_clock 的 termination_grid 和 MCP `lnb_ifd_multiband` 的 clock.adc_rx。Lean `ifd_load_ratio` 证明正电阻并联后反射系数与整数比表达等价。`ifd_load_grid` 验证九点分母、数值范围和绝对值界。`ifd_rear_geometry` 用整数微米核对焊盘间隙、跨度、宽度和短线长度区间。这些结论不涵盖真实传输线。

tests/test_ifd_clock.py 用有理数和原理图核对极性及九点计算。tests/test_ifd_pcb.py 从板图检查两颗底面电阻、角度、丝印层、焊盘、过孔和四条 45° 线。tests/check_ifd_copper.py 读取新导出的八层铜、钻孔、飞针、底面钢网、阻焊和丝印，检查近端走线连通及开口。tests/check_ifd_power.py 另用 12 个理想传输线阶跃算例复核，不能替代封装和叠层仿真。

## 版本和历史记录

Lean `patch_log_step` 证明首版为零时，若条目数为补丁号加一，前插一项后条目数和下一补丁号仍满足同一关系，去掉新项可原样恢复之前的列表。该证明不验证 Git 文件和日志陈述。实际文件由 [Python 版本检查](../tests/check_version.py)和[临时仓库回归](../tests/test_version.py)核对。MCP 沿用初始化响应 serverInfo.version 和结果 version 字段，tests/test_mcp.py 以 Cargo.toml 版本独立比对。

## 插槽入口判据

### U25 启动消隐与充电

只读 `lnb_ifd_multiband` 可传 `charge_case`，依次为 C219 与模块侧总电容上界（1～1000 µF）、5 V 处负载上界（0～1735 mA）、进入保证供电电流前的时间上界（0～4294967295 µs）。三项均为整数。缺少该组输入时，`entry.charge_upper_us` 和 `entry.charge_before_timer` 为 null。不能用下游电容的最小值核算启动，也不能用总电容最大值核算过压。

[Rust](../firmware/src/ifd_entry.rs) 将 39 nF ±2%、温度系数 30 ppm/K 和 100 K 偏移与 TSTART 比较器及充电电流的上下端组合，向外取整得 9872～13965 µs。达到 9872 µs 也不判提前完成。在压差仍大于 400 mV 且导通电阻不超过 230 mΩ 的假设下，限流下界取 1737 mA，另留 1 mA 给寄生负载。仅适用于正向充电，源端不超过 12.96 V，负载不超过峰值乘以 min(VIN12_F / 5 V, 1)。

用总电荷除以总容量得两端电压的加权平均值。正向充电时该值不低于 VIN12_F 且不高于 SW_OUT。均值达到 12.56 V 前应已首次满足压差复位条件。按 0、1、2、3、4、5、12.56 V 分段，把各段上端的负载向上取整至 mA。容量上界乘各段宽度（mV），除以 1736 mA 扣除该段负载后的净电流，向上取整至 µs 后求和，再加起始延迟。采用 230 µF、1500 mA 和 60 µs 可得 9473 µs。超过预算表示无法由此证明通过。不得反推必然锁断。

[Lean](../proofs/LNB.lean) 的 `entry_charge_mean`、`entry_charge_time`、`entry_charge_demand`、`entry_charge_round`、`entry_charge_six`、`entry_charge_width` 与 `entry_charge_230` 证明均值次序、每段供电和电荷条件下的时间界、负载舍入、正分母、分段相加、整数范围和 230 µF 示例。[Python](../tests/test_ifd_entry.py) 用分数独立复算并拒绝非法输入。这里只证明条件模型，不证明电路满足假设、复位后不再跌落、短路耐受、实物过流动作或可以采集。[ngspice 对照与限制](../hardware/ifd/adi/entry.md#启动和锁断)。

### 运行许可与过压

[U25 硬件和模型](../hardware/ifd/adi/entry.md)由 [no_std Rust](../firmware/src/ifd_entry.rs) 核查供电建立后的观测窗口。只读 MCP `lnb_ifd_multiband` 的 `slot_window` 与启动轨迹同轮提供，缺测字段不补值。原 `startup_match` 只判断启动轨迹，加入插槽条件的结论见 `entry.power_chain_match`。任何结果均不许自动启动。

- `entry_load_floor` 证明 R110 = 2490 Ω 的限流包络向外取整为 1737～1878 mA。软件继续按 1696 mA 检查，未因硬件改动上调。`entry_slot_power` 证明先乘后向上取整的判定与 µW 整数比较等价。`entry_bounds` 覆盖五个 u32 输入中参与功率算术的三项和 u64 中间量。
- `entry_divider` 证明 R107、R108 两臂、漏电及比较器连续区间内的触发及恢复门限界。`entry_rounding` 证明同组有理数使用整数分子，最后向外取整至 mV 的结果。两份网表和原理图第 30 区须同时区分 R105 475 kΩ 与 R107 470 kΩ。
- `entry_rc_step` 证明利用 1 − x ≤ exp(−x) 给单个区间的 RC 充电幅度取上界，并保留单调性。`entry_rc_round` 证明向上取整后增加量不超过剩余差值，`entry_rc_width` 验证各乘积及末段误差叠加的整数范围。`entry_rc_tail` 以电荷守恒核对断开后的终值。`entry_rc_poles` 核对两节点 RC 一阶时间常数之和及乘积。证明范围不含开关器件模型、PCB 寄生、控制环路或热容量。
- 可选 `series_case` 按顺序给出初始电压、SW_OUT 最大电压（均为 0～60000 mV 的整数，前者不大于后者）、整个正向脉冲时长上界（正 u32，ns）、下游电容下界、C219 上界（均为 1～1000 µF 的整数）和附加正向误差（u32，µV）。隔离后仅允许 C219 继续供电。以 R111 最小 324 mΩ、16 个等分区间计算。每步将剩余电压乘以 min(1, 时长 / (16 × 324 × 下游电容))，向上取整到 µV 后加回。随后按两电容电荷分享补足尾段上界。输出 entry.damped_upper_uv 和 damped_below_limit。缺输入返回 null。仅作独立假设检查，禁止替代实测或更改接收许可。见[分数与指数对照](../tests/test_ifd_entry.py)、[ngspice 与双极点解](../tests/check_ifd_power.py)。
- `entry_surge` 证明有界单调上升时的充分条件。`entry_surge_width` 验证最大 u32 输入在 u64 累加不溢出。只读 lnb_ifd_multiband 的可选 `surge_bounds` 依次为正的最大电压上升率 mV/µs、正的有效隔离总时间 ns、额外正向上冲及误差 µV。三者都用保守整数上界。时间需覆盖检测 RC 和残余导通。结果 `entry.surge_upper_uv` 为 13851000 加前两项乘积再加第三项，严格低于 14000000 才令 `surge_below_limit` 为真。未输入时两项返回 null。该计算只筛查设计假设，独立于运行观测，不能作为电源许可。对无界阶跃、回灌或未约束振铃不成立。电压上升率与 slot_window 的电流变化率单位不同。
- `entry_chain` 用 `clk_combined_gate` 证明插槽、供电斜坡和时钟至 ILAS 三者都明确通过才返回真。任意明确失败优先于缺测。
- [独立回归](../tests/test_ifd_entry.py)枚举容差、核对封装与实网、测试边界、畸形数据和四种接收配置。Lean 不证明 Rust 与模型自动等价，不证明输入真实、保护动作、散热、插槽时序或采集连续。

## 接收卡三路 0.975 V 供电调整

Lean `ifd_trim_dc` 使用有理数对照 LT3041 设定的最小与最大端点、最大负载 518.4 mA 在 30 mΩ 的压降，以及 PG 分压上界。tests/test_ifd_adi.py 用整数微欧检查 R66、R69、R72 与 R99～R101 的实际串联网络和料号。tests/check_ifd_power.py 对同版 Gerber 独立运行负载升降阶跃。以上仅核验指定静态极限和简化电路，不证明实际负载下环路稳定、时序或温升。
