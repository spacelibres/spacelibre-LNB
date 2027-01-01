# V1 整机时钟、接收与采样

[硬件 V1](../hardware/lnb-v1/README.md) · 冻结时配套软件 0.0.21 · PCB 3fd0227d · 原理图 dd475edc。只接收一个频槽。[主控资源、存储与外机分工](system.md)。按[电路图](../hardware/lnb-v1/pcb/V1.pdf)、[逐脚网表](../hardware/lnb-v1/pcb/V1-pins.csv)、[铜图审查](../hardware/lnb-v1/pcb/V1-review/README.md)和 [Rust 接收控制](../firmware/src/receiver.rs)交叉检查。当前状态为离线验证，未批准投板或上电。

配套接收卡采用 [SpaceLibre-IFD](../hardware/ifd/README.md) 的 PCIe 方案。全高 Gen3 ×4 使用 [SLIF 2](../hardware/ifd/sdr/interface.md)，首样本序号以复样本计，硬件时戳以 ADC tick 计，[ADI 主版](../hardware/ifd/adi/README.md)每个复样本跨 8 tick，国产备选跨 4 tick，变体切换须断段。同步声明不能绕过状态机。[ADI 接收图](../hardware/ifd/adi/review/IFD-ADI.pdf)中 J4.11 和 J4.18 经排线分别接 U4、U3 高阻输入，负载和断电状态待测，J4.20 暂不接通。硬件同步条件仍未满足，IFD 独立试采不得作为本页 Stream 放行证据。

[SLIF 3 多带记录](../hardware/ifd/sdr/interface.md#slif-3-多子带诊断)只用于 ADI 诊断。单、双、四带每带相邻两点分别跨 8、16、24 个 ADC tick，带间同拍。J4 外部输入不提供 LNB 锁定证明。新诊断头不进入原 V1 单轮许可检查。

[V2 接收与时钟设计](../hardware/lnb-v2/README.md)采用 2000 MHz 中频，独立分配主控、定时器和锁定接口。IFD 按[上游版本](../hardware/ifd/README.md#频率和采样)选用 1975 或 2000 MHz，模式变化必须划分新的观测段。本文的 V1 时序与寄存器不能直接写入 V2。

## 时钟边界

```text
USB-C J3 5 V → U9 D3V3 → R40 → V3_CLK → G1 25 MHz TCXO → U5
    U5.6 常开 ┬ R63 → HSE_25 → U7.5 PH0 → HSE → SYSCLK / TIM2
              └ U19 → R21 → CLK_25 → J4.18 → 外部高阻参考输入
    U5.3 受控 ─ R11 / R12 → C3 → U2.6 → PLL / LO
    U7.2 PC13 → U5.7 使能           U7.15 PA5 ↔ J4.20 预留
J3 5 V ── U12 V5 ── U1 及 U3 / U4 / U27 三路稳压 → U2
J1 → ADL8107 → FL1 → ADMV4640 → J2 1.975 GHz IF → 外部采样接收机 → 原始数据和独立时间戳
```

- USB 电压稳定后，U9 为 G1 和 U5 供电。按 [U5 引脚与真值表](https://assets.nexperia.com/documents/data-sheet/74LVC2G125.pdf#page=3)，1 脚接地，6 脚驱动 U19.2。U19 由 D3V3 和 C99 供电去耦，4 脚经 R21 的 33 Ω 输出至 J4.18，邻脚 17、19 接地。额定电平兼容性及电容性负载需核实。禁止直接 50 Ω 终端、向接口反驱或把接收机输入当电源。接收机关机时也须满足输入耐受要求。
- R39 将 U5.7 上拉到 V3_CLK，复位时 U2 支路默认关闭。仅在射频供电确认后才让 U7.2 PC13 开漏拉低。R11 为 150 Ω，R12 为 51 Ω，C3 交流耦合。实际幅度、共模和谐波应在 U2.6 复核。对照 [ADI 数据手册](https://www.analog.com/media/en/technical-documentation/data-sheets/admv4640.pdf)和 [UG-1644 测试条件](https://www.analog.com/media/en/technical-documentation/user-guides/eval-admv4640-ug-1644.pdf#page=4)，不能把信号源设定的 dBm 直接套用到逻辑波形。
- 射频关闭、主控复位时，J4.18 不依赖 MCU 翻转使能。USB 拔出、欠压或 U9 掉电会失去参考。PC13 仅受软件控制，非受控 V5 突降及 CC 硬件撤权可能先于软件关闭 2Y。需实测断电注入和引脚瞬态。U9 与数字负载共用，须对照空闲、USB 传输、SPI 轮询和实际 FPC 带载时的相位噪声与 IF 杂散。
- 只有接收机确认锁到 J4.18，才能说两端共用频率基准。U7 时间戳、UTC、采样起点、LO 初相和载波相位不随之统一。J4 没有已验证的 PPS 或硬件触发链。采样端须提供独立硬件时间戳、锁定和采样计数，禁止用 USB 到达时间代替。

## 共参考及同步预留

### 上电和运行

1. 复位后先在内部安全时钟启动。U7.15 PA5 保持模拟高阻、无上下拉，RF_REQ 低。核实 VOS、Flash 等待周期和电源后，在 HSE 关闭且 HSERDY 清零时配置 HSEBYP=1、HSEEXT=1。PH0 由外部 HCMOS 驱动，PH1 保持未连接。使能 HSE 并用独立时基限时等待，开启 CSS 和 NMI，选择 HSE，读回 SW=SWS=2。只接受直接 HSE 25 MHz，AHB 和 APB1 分频编码均为 0。USB 需要另外合规的 48 MHz 内核时钟，启动、看门狗及低速域不能据此算作共用 25 MHz。
2. TIM2 由同源 APB1 定时器时钟驱动，配置为连续向上计数。先装入 PSC=0 和 ARR=0xFFFFFFFF、产生更新事件、清状态，再启动计数。每刻度 40 ns，约 171.799 s 回卷。适配器应以更新中断和一致读取扩展计数，记录溢出、复位、停钟和漏中断。没有连续性证据就废弃本轮，禁止将当前 CNT 当作绝对时间。传给状态机的 now_us 是单调微秒值，不能代表每个采样点的时间。
3. [Rust 核心](../firmware/src/clock.rs)定义上电顺序和每次接收前的寄存器检查。适配器必须锁存 CSS 故障，即使 CIFR 已被中断清除也要上报。先撤销采样、静音、关闭 U2 参考与射频，再排查恢复。Stop 清状态后重新验证并获取新 epoch。恢复 HSERDY 不能恢复原有相位。独立时钟镜像遇到故障即停止并记录故障，接收联锁仍以离线回放验证。
4. U5.1 固定接地，U5.6 在源端分成 R63、U19 两支。[U19 单向非反相缓冲](https://assets.nexperia.com/documents/data-sheet/74LVC1G34.pdf)隔开排线负载，传输延时和电源耦合仍需校准。J4.20 经 SYNC_IO 接 U7.15 PA5，可选 AF1 TIM2_CH1，J4.19 为邻地。现阶段保持高阻，禁止外部驱动，未配置为 PPS 输入或输出。确认方向、电平、共地、掉电耐受及保护后，再选输入捕获或输出比较，并在采样机记录同一事件对应的硬件样本序号。UTC 还需要带秒号的可信时间源和延迟标定。

依据 [ST DS13086 封装图](https://www.st.com/resource/en/datasheet/stm32u585ci.pdf#page=96)、[复用表](https://www.st.com/resource/en/datasheet/stm32u585ci.pdf#page=136)、[AN5373 §4.1.2](https://www.st.com/resource/en/application_note/dm00640034-getting-started-with-stm32u575585-mcu-hardware-development-stmicroelectronics.pdf#page=26)、[CMSIS 寄存器位](https://github.com/STMicroelectronics/cmsis-device-u5/blob/main/Include/stm32u585xx.h)和 [ST LL 时钟选择](https://github.com/STMicroelectronics/stm32u5xx-hal-driver/blob/main/Inc/stm32u5xx_ll_rcc.h)。HSERDY 与计时器读回只证明配置符合预期。核对外部频率必须使用独立校准基准，同一 G1 驱动的计数器不能测出自身的绝对频差。

### 引脚与温度验收

[ST 表 78](https://www.st.com/resource/en/datasheet/stm32u585ci.pdf#page=214)要求数字模式下 OSC_IN 的高、低电平分别满足 ≥0.7 VDD 和 ≤0.3 VDD，占空比 45%～55%。限定 VOS 1～3 时高低电平各不短于 7 ns。40 ns 周期下 45% 对应 18 ns。[G1 数据表](https://abracon.com/Oscillators/ASTX-H11.pdf)在半电源处给出的对称度也是 45%～55%，未给缓冲器和负载留出全容差占空比裕量。15 pF 负载规格针对 G1 输出端。U5 的两个输入及板级寄生在此端，R63 接 U5 输出，R21 接 U19 输出。须在空载、实际线束、外机掉电、温度角落和 USB 高活动下分别验证 U7.5、J4.18、U2.6。

[36 组双支路试算](../hardware/lnb-v1/pcb/V1-review/simulation/README.md#共参考负载试算)中 PH0 的 36 组占空比均在对照范围内，J4.18 的 4 个边界点略超出。外机指标未知。温度也是共模风险。[热模型](../hardware/lnb-v1/pcb/V1-review/simulation/heating/README.md)中 G1 接触区典型 53.6 °C，高温弱散热 111.3 °C，高温加强散热 61.9 °C。四处绝缘导热、3 K/W 底板假设下高温弱散热降至 63.7 °C。G1 工作范围为 −30～75 °C，需验证实际机壳和导热件，不能拿板温代替器件温度。冻结高温弱散热运行。

### 本地基准与 Starlink 空口

|对象|公开研究与 V1 决策|
|---|---|
|频槽与本振|[ADMV4640 Rev.B](https://www.analog.com/media/en/technical-documentation/data-sheets/admv4640.pdf#page=23)采用 25 MHz PFD 和整数分频。CH4 的 N=192，LO=2×192×25 MHz=9.600 GHz，11.575 GHz 槽中点落在 1.975 GHz IF。G1 单独温稳项 ±2.5 ppm 折算 LO 约 ±24 kHz，不含初差、负载、老化及卫星运动。重锁后重新捕获相位。|
|符号和帧|[Humphreys 等的波形参数](https://radionavlab.ae.utexas.edu/wp-content/uploads/starlink_structure.pdf#page=11)给出 240 MHz、1024 点、32 点循环前缀、234.375 kHz 间隔、4.4 µs 含前缀符号和标称 1/750 s 帧长。一个符号相当于 110 个 G1 周期，循环前缀约 133 ns。每帧为 33,333⅓ 个周期，三帧恰为 100,000 周期。禁止用固定的 33,333 周期外推帧边界。文献的信道中心定义还含半个子载波间隔，比较频偏时要明确槽中点与该定义相差 117.1875 kHz，不能把差值直接判为多普勒。|
|卫星时钟|[Qin 等的多代卫星观测](https://arxiv.org/abs/2501.05302)记录了帧定时突变和高抖动时段，约 15 s 的调整现象不提供可靠 UTC 秒标。保留原始到达时刻和异常标志，不能按固定周期删除或强行对齐。|
|载波与采样|[Lin 等](https://www.ion.org/publications/abstract.cfm?articleID=20065)研究频偏、漂移与老化，[Psiaki 和 Bowman](https://www.ion.org/publications/abstract.cfm?articleID=20760)分别跟踪载波、码载差与到达时间。采样端需独立估计载波频偏、宽带时间伸缩与采样率偏差，结合帧同步和导频检查相位残差。共用参考只减少接收端独立漂移。重锁、卫星切换、丢样和相位不确定时分段，不能仅凭相位残差断言周跳。|

[2026 年 Ku 下行导频研究](https://www.nature.com/articles/s44459-026-00075-6)报告跨帧载波相位可能不连续。接收机应保留每帧同步置信度和相位残差，先按帧获取和估计，与计数缺口、失锁事件分别记录。跨帧接续需另有相位连续证据。[Morgan 等 2026 年 11 月预印本](https://arxiv.org/abs/2611.13655)的到达时间实验另外引入按波束提供的轨道和时钟模型。V1 没有这些改正信息，不承诺仅靠下行信号取得 UTC 或文献中的定位精度。

V1 只输出模拟 IF。外机应同时确认 ADC 采样和接收机本振实际采用 J4.18。CH6 录波 250 MS/s 可覆盖名义 240 MHz，转换到论文采样网格的名义比为 24/25，仍需抗混叠和跟踪时基。CH4 的 50 MS/s 只有局部频带。用户 WAV 为 640 kS/s，中心和 I/Q 顺序不确定。当前记录用于频谱与干扰回归，没有同步的硬件事件，也没有证明 OFDM 解调、绝对时间或无周跳。

## 一次完整采集

|阶段|放行依据和动作|失效处理|
|---|---|---|
|Off|RF_REQ 低，静音，ON 低，PC13 释放。常电参考独立运行|参考缺失需重新验证|
|Power|确认 CC 消抖、OUT1 低、控制权和外部许可，再请求 RF。等待电源与 J4 参考有效|未获许可或超时则撤权|
|Feed|开通 U5.7 控制的内部支路。下一次观测确认 U2.6 后才允许 SPI|禁止拿启动延时冒充有效电压或时钟|
|Enable|按 [Rev. B 第 23 页](https://www.analog.com/media/en/technical-documentation/data-sheets/admv4640.pdf#page=23)冷启，在测试信号接入前将 DSA 置 20 dB。核对 ID、偏置、掩码、综合器、充电泵及 DSA 后请求 ON，等待实际 RXON|读写故障或不一致即停止|
|Lock|保持静音，先写并回读 0x103 和 0x24E，依次写 0x20C、0x20E、0x201，最后写 0x200 触发校准，回读确认。连续两次同一轮次的 MUXOUT 高且 0x24D bit0 为 1，期间无失锁沿|未合格继续静音，超时停止|
|Settle、Arm|解除本地静音，等 IF 稳定和外部 ADC 参考锁定。只发一次 arm 事件。收到属于本轮次的新硬件同步事件后才进入 Stream|提前到达的本轮事件报错，旧轮次不放行|
|Stream|每次新观测最多核准一个采样块。只有 Track 可以拼接。保留原始样本，间断、相位不确定或疑似周跳单独记录|失锁、漏检、时间倒退、掉电或 ADC 失锁撤销采样并锁存故障|
|External|先给外部控制器确认供电和参考，保持本地 ON 低、MUTE 高。本地不读写 SPI，也不签发采样许可|外部必须独立落实静音、SPI 和停采，切换控制权前先停机|
|Fault、Stop|先停采、静音、撤销 ON、释放 PC13，再撤销 RF_REQ。J4.18 保持常开。故障原因保留到 Stop|排除原因并确认放电后，重新冷启。不得拼接中断前后数据|

切频时保持供电和 25 MHz 输出，先停采、静音，更新 epoch，重新调谐和获取采样许可。复位后由主机使用持久化的上一轮次调用 `Receiver::resume`，只恢复编号，每次 arm 之前保存新编号。若编号不可恢复，必须开启独立会话、清空队列并隔离旧记录。溢出即停机。连续跟踪的数学边界见[验证说明](verification.md)。

## 控制接口与可复核输入

`Receiver::service` 通过 Board 和 Registers 接收真实适配器或离线替身。每次输入一帧四字节。Stop 为 [1,0,0,0]，本地启动或切频为 [1,1,槽号,0]，外控为 [1,2,0,0]，轮询为 [1,3,0,0]。槽号 1～8。末字节保留为零。未定义的帧进入安全状态。状态包为 13 字节，依次为协议 1、Phase、Reason、槽号、标志、8 字节小端 epoch。标志由低到高分别为 RF_REQ、ON、MUTE、内部参考使能、允许采样、J4 参考有效观测，余位为零。状态枚举按源码顺序从 0 编号。

只读 MCP 工具 `lnb_receiver` 接受以下字段。每次调用从关闭状态开始，返回 `hardware_run=false`，记录每步的总线操作、引脚请求、状态包与采样块判定。寄存器替身可检查流程，不能模拟芯片内部校准或物理总线时序。

|字段|约定|
|---|---|
|limits_us|4 个正 u64。依次是 Power、Feed、Enable 各自的超时，Lock 超时，Settle、Arm 各自的超时，以及相邻观测最大间隔。阶段超时在达到边界时触发，观测间隔允许相等。实机需由台架给出|
|clocks|与 steps 同行数。每行依次为 RCC 的 CR、CFGR1、CFGR2、CIFR、APB1ENR1 和 TIM2 的 CR1、SMCR、PSC、ARR 九个 u32，再加中断或失续锁存位 0 或 1。缺少全部或某行 null 返回 mcu_clock_valid=null，启动或运行即报 Clock。与 j4_valid 独立|
|tim2|与 steps 同行数，每行是高字前值、CNT、高字后值三个 u32 和 UIF 挂起或失续标志 0/1。缺参数、行 null、高字改变或标志置位时 tim2_ticks 为空。启动和运行要求有效刻度整除 25 的商等于该行时间，否则 Clock。硬件应先重读竞态，不能补造计数|
|last_epoch|可选 u64，缺省为新会话 0|
|steps|1～128 行。每行依次为单调微秒时间、操作码、槽号、保留零、标志、0x24D 观测、同步事件 epoch、故障注入码。后三项可为 null|
|标志位 0～6|CC_OUT1、CC_OUT2、CC 已消抖、EXT_SEL、RF 电源合格、常电参考有效、RXON 已生效|
|标志位 7～13|MUXOUT 高、锁存的失锁沿、漏观测、IF 稳定、ADC 锁定、外部故障或禁止上电、U2.6 参考有效|
|故障注入码|0～2047 对指定地址的读值翻转最低位。2048 加地址模拟写失败。4096 加地址模拟读失败。仅限离线测试|
|blocks|可选，行数与 steps 相同。无块填 null，否则为首样本序号 u64、样本数 u32、以采样周期计的独立时间戳 u64、轮次 u64、累计相位 i64、预测增量 i64、误差界 u32、相位可信 0 或 1。相位单位为微周|

[回归输入](../tests/test_receiver.py)是合成状态事件。[CH4、CH6 录波](../hardware/lnb-v1/pcb/V1-review/replay.md)按独立 IQ 模型处理。1204-17-18.wav 仅作相对基带分析。三者均没有实板同步证明。

## 实物放行前

1. 复核[工厂包和接触净空](../hardware/lnb-v1/fabrication/V1/README.md)、参考地、四个盲孔、USB 涌流、ADM7170 容差及热界面。按[关断仿真](../hardware/lnb-v1/pcb/V1-review/simulation/heating/README.md)选择待测工况，禁止从模拟板温反推固件温度阈值。
2. 同一时基采集 VBUS、D3V3、V5、G1.3、U5.7、U7.5、J4.18 和 U2.6，覆盖启动、关断、重启、切频、CC 降档和主控复位。记录最短脉宽、缺边沿、相位差、抖动、过冲和接收端锁定。射频关闭期间若 VBUS、D3V3 稳定仍出现丢周期，保钟验收失败。
3. 按[首板检查表](../hardware/lnb-v1/pcb/V1-review/design-review.md)核对噪声、回波、温升和外部硬件时间。U7 无三路电压回读，也没有独立热切断或本地 ADC 采样链。时钟镜像含启动、故障停机和 TIM2 更新中断。完整接收应用、SPI/USB、失锁中断、看门狗及接收机适配未上板。调度完全停止时软件无法自行撤权。
