# V1 主控、时钟与接收机分工

[硬件 V1](../hardware/lnb-v1/README.md)，冻结时配套软件 0.0.21，PCB 3fd0227d。按[一页原理图](../hardware/lnb-v1/pcb/V1.pdf)、[逐脚网表](../hardware/lnb-v1/pcb/V1-pins.csv)和[接收时序](receiver.md)评审。只保留一个 V1。目标是让外机复用 V1 的时钟和调谐控制。板上没有宽带 ADC、IQ 存储或绝对时间源。

当前 [ADI 主版](../hardware/ifd/adi/README.md)采用全高 PCIe Gen3 ×4、2950 MS/s、片内八抽一和两路 JESD204B。[国产备选](../hardware/ifd/sdr/README.md)保留八路原始数据与 FPGA 数字下变频，Windows 与 Linux 共用 [SLIF 2](../hardware/ifd/sdr/interface.md)。原图四路复数据是早期 TI 评审方案。V2 仅保留中频预置，等待完整参数。

上文为单带基线。ADI [同源双、四带](../hardware/ifd/adi/multiband.md)分别为 16、24 抽一，使用 SLIF 3 诊断格式。时戳是采样域计数，U7 保持调谐权，接收卡不能向 J4.18 反驱。不同版本和模式不跨段拼接。

[SpaceLibre-IFD 接收卡](../hardware/ifd/README.md)承接下文的外部采样职责。[连接表](../hardware/ifd/lnb-interface.csv)列出板间逐脚对应关系。[主版采集电路](../hardware/ifd/adi/review/IFD-ADI.pdf)已纳入 ADC、时钟和 FPGA 球位，同工程的 [PCB](../hardware/ifd/adi/review/PCB.svg) 包含 J3 双面金手指与高速走线。[时序电源、配置存储和复位](../hardware/ifd/adi/startup.md)已接入，仍须验证锁相、功率、保护和 FPGA 顶层，不能插机。规划由主机通过 PCIe 采集一槽 I/Q，U7 保留调谐权。下文 240 和 250 MS/s 为速率比较，IFD 设计工作点为 368.75 MS/s，含过量程位的净载荷 1.475 GB/s。

[LNB V2](../hardware/lnb-v2/README.md)沿用 J2 同轴端口和 J4 参考及锁定接口目标。J2 中心改为 2000 MHz。IFD 以独立模式保留 V1 的 1975 MHz，详见[接收预置](../hardware/ifd/README.md#频率和采样)。V2 的国产主控与射频器件单独评审。本文的 STM32、寄存器、计时和仿真只适用于 V1。

## 系统边界

|环节|V1 负责|采样机或主机负责|本版证据|
|---|---|---|---|
|参考|G1 → U5.6 → R63 → U7 PH0。U5.6 另经 U19、R21 到 J4.18。U5.3 受控送至 U2|用高阻输入锁定采样时钟与接收机本振，单独报告两者锁定，校准排线及本机延时|网表、Gerber、[负载扫描](../hardware/lnb-v1/pcb/V1-review/simulation/README.md#共参考负载试算)。未知实际负载、相噪及偏斜|
|控制|U7 做唯一日常控制器。解读 USB-C 电流许可，引导上电、冷启、选频、衰减、读回和静音|只下达目标槽号与启停，保存会话、轮次和故障，避免重复驱动 ADMV4640。外控模式只在停机后交接|[Rust 状态机](../firmware/src/receiver.rs)和模拟总线。尚缺硬件传输驱动|
|计时|TIM2 计本地刻度和控制事件。错读、停钟、重启终止本轮|记录首样本序号、连续硬件时间戳、样本总数、缺口、轮次与 ADC 锁定。J4.20 电气定义确认后才可做同步试验|板级启动镜像和合成事件回归。没有实物同步脉冲|
|信号|J1 → U1 → FL1 → U2 → J2 单通道模拟 IF，槽中点对应 1975 MHz|模拟选带、变频或合适的带通采样、抗混叠、ADC、数字下变频、缓存和录波|[录波回归](../hardware/lnb-v1/pcb/V1-review/replay.md)没有经过实板|
|OFDM|提供本振设定、锁定、换频和故障上下文。只对外部提交的块元数据做接续检查|用同步序列和导频跟踪帧、载波频偏、采样频偏与多普勒。保留原始相位和不确定度|[研究依据和判据](receiver.md#本地基准与-starlink-空口)。未完成空口解调与绝对授时|

正常工作时，外机从 J2 取 IF，从 J4.18 取参考，J4.17/19 就近接地。无需另一套 LNB 选台 MCU、射频 SPI 写表或另一颗自由运行的 LNB 参考。外机仍需要符合其 ADC 和本振要求的时钟合成、输入调理和失锁检测。J4.18 不能直接接 50 Ω，J4 不供电。禁止把预留信号当成已经可用的 PPS。

### 计时和带宽预算

- 启动后 SYSCLK、AHB、APB1 和 TIM2 采用 G1 的 25 MHz，不作分频。每刻度 40 ns，精度随同一 G1 漂移。TIM2 低字每 171.79869184 s 回卷。更新中断累加高字，读取前后核对高字和 UIF。传给控制器的整微秒舍弃小于 1 µs 的余数，原 64 位刻度另存。CPU 启动与故障回退、独立看门狗和 USB 内核时钟不属于此承诺。
- G1 标称温稳项 2.5 ppm 单独作用时，1 秒可偏 2.5 µs，1 分钟可偏 150 µs。同源不能校正自身频率。实板要用独立标定的频率计和双通道示波器同步测 PH0、J4.18、U2.6。需要 UTC 时还须秒标、秒号和路径延迟。启动、重锁、换星和跨帧的载波相位需重新检验。
- 以[公开波形的 240 MHz 采样网格](https://radionavlab.ae.utexas.edu/wp-content/uploads/starlink_structure.pdf#page=11)为例，假定每个复样本 I、Q 各 16 bit。240 MS/s 需要 960 MB/s，一毫秒 960000 字节。250 MS/s 需 1 GB/s。两者均超过板载 USB FS 能力，前者一毫秒已经超过 U7 全部主 SRAM 的 802816 字节。外机保留高吞吐总线和存储，V1 只交换低速命令、状态与块摘要。不可把 40 ns 的计数刻度当成 4.17 ns 的 ADC 样本时标。
- 每段数据需绑定独立会话、轮次、调谐设置、本地刻度、参考和锁定观测、首样本和样本数。切频、重新上电或丢样时关闭旧段。同步方向未知期间，真实采集不能凭软件时间进入已同步状态。缺失观测填空或停止，不得以固定延时补齐。参见[采集状态表](receiver.md#一次完整采集)。

## U7 逐脚使用

[引脚清单](../firmware/board/u7-pins.csv)逐项对照 STM32U585CIU6 原生符号、网络和用途。[自动检查](../tests/test_u585.py)核对 49 个编号，34 个已连接，包含供电、复位、调试和裸焊盘。未接的 15 个脚没有引至 J4。

|端口|分配及限制|
|---|---|
|PH0、PC13、PA5|PH0 输入 HSE，PC13 开漏使能 U2 支路，PA5 可选 TIM2_CH1。现保持 PA5 模拟高阻无上下拉|
|PA15、PB3、PB4、PB5|SPI1 规划为片选、时钟、读、写。保留 SWD 两线调试，避免启用复用这些脚的跟踪功能。初始化和总线时序仍需实测|
|PB6、PB7、PB9、PB8|静音、接收使能、电源请求、控制权观测。控制权变化必须停机。U15 硬件逻辑独立于软件|
|PB12、PA8、PB13|通过 U18 连接 U2 的 GPIO1～3。方向应匹配 U2 配置，不得当成独立扩展引脚|
|PA3、PB14、PA4|CC_OUT2、CC_OUT1、MUXOUT。PA4 规划捕获失锁沿并与 SPI 回读交叉确认。不能由这些脚推出三路电压、实际频率或结温|
|PA11/12、PA13/14|USB FS D−/D+ 和 SWDIO/SWCLK。USB 仍需独立合规的 48 MHz 时钟、协议栈及实机枚举|
|PC14/15、PH1、PA0/1/2/6/7/9/10、PB0/1/2/10/15|未布线，应用保留高阻。无外接低频晶振、串口、并行采样总线或外存。多余引脚不增加高速分支和对 RF 的耦合|
|VBAT、NRST、PH3、VCAP、VDDA/VDD、VSSA/VSS、EP|VBAT 与 D3V3 同源，无独立电池保持。其余用于复位、启动选择、稳压旁路、供电和地|

## 链接和存储分配

依据 [ST DS13086 内存组织](https://www.st.com/resource/en/datasheet/stm32u585ci.pdf#page=28)、[ST CMSIS 地址与 IRQ](https://github.com/STMicroelectronics/cmsis-device-u5/blob/main/Include/stm32u585xx.h)和 [RM0456](https://www.st.com/resource/en/reference_manual/rm0456-stm32u575585-armbased-32bit-mcus-stmicroelectronics.pdf)。[链接脚本](../firmware/board/v1.ld)采用普通非安全地址、TZEN=0、默认启动映射，禁止据此自动修改选项字节。下表是边界预算，未分配的区域不计作运行占用。

|区域|起点|预算|用途|
|---|---|---:|---|
|Flash APP|0x08000000|1024 KiB|向量及代码。后 1024 KiB 不映射，不写日志|
|SRAM1 CORE|0x20000000|128 KiB|固件状态和静态区，当前镜像要求 .data 与 .bss 均为空|
|SRAM1 HOST|0x20020000|32 KiB|控制通信缓冲预留|
|SRAM1 STACK|0x20028000|32 KiB|主栈向下，初始 MSP 0x20030000。未测最高占用|
|SRAM2 TIME|0x20030000|56 KiB|前 24 字节为时钟状态，其余计时事件预留。另留 8 KiB|
|SRAM3 EVENTS|0x20040000|256 KiB|事件、故障与块索引预留|
|SRAM3 WORK|0x20080000|192 KiB|诊断暂存预留。另留 64 KiB|
|SRAM4 LP|0x28000000|16 KiB|低功耗状态预留，未启用|

主 SRAM 共 784 KiB，预算映射 712 KiB。为可选 ECC 在 SRAM2/3 扣除容量，未开启 ECC 或验证实际选项。备份 SRAM 不参与预算。此次本地 release ELF 的向量为 640 字节、代码和常量为 1564 字节、静态状态为 24 字节。不同工具链可能改变代码长度，不含调试文件开销和动态栈使用。构建命令见[根目录](../README.md)。

## 时钟镜像与首板验证

[板级 Rust](../firmware/board/v1_clock.rs)只验证启动与计时。复位后保持 PB6 高、PB7/PB9 低、PC13 释放。由 MSI 启动，核对 VOS3 和 Flash 等待周期，配置数字 HSE 旁路和 CSS，切换后读回时钟树。启动 TIM2 和 IRQ45，确认计数变化。时钟故障进入停机，禁止自动续接。未运行 USB、SPI、U2 初始化或 ADC 采集。

- SWD 读取 0x20030000 的六个小端 u32，依次为序号、有效状态、快照高字、快照低字、中断累计高字、故障码。先后读序号，要求相同、偶数、较上次有更新，有效状态为 1 且故障码为 0。只拼接快照的两个字。正常更新间隔至少 250000 刻度，约 10 ms，不能用 SWD 读出间隔校准频率。
- 故障码 1 为初始化失败，2 为运行时读回异常，3 为异常或 NMI，4 为 panic，5 为异常更新中断，6 为高字溢出，7 为计数倒退，8 为更新中断未使能。复位后重新开始会话。调试器暂停、状态停更、奇数序号不恢复或中断长时间被屏蔽时丢弃区间。单个 UIF 无法表示多次漏服务的回卷。
- 上板应至少跨两次回卷，对比独立计数器与示波器，复核断钟、复位、线束加载和机壳升温。不能用本地通过的 ELF 测试证明上电成功。射频使能还需[电源、热和实物条件](../hardware/lnb-v1/pcb/V1-review/prototype.md)，当前不得据此直接投产。
