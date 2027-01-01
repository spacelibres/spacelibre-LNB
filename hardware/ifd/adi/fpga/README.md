# U6 · XCAU15P-2FFVB676I

[板级电源和复位](../startup.md) · [676 球对照](U6.csv) · [约束](board.xdc) · [Vivado 工程入口](project.tcl) · [板端引脚](../review/signal-map.csv)

**完成范围**　板上连接已画入原理图和 PCB。Rust 启动控制可生成 ROM。工程脚本描述控制子图、按模式连接 FIFO、位宽转换和字节重排的 AXI4-Stream 子图，以及待集成 IP，尚未在 Vivado 中运行。没有可下载到 U6 的顶层或位流。

## 管脚分配

|用途|板端连接或处置|
|---|---|
|配置和调试|AA10、AA9、AF12 设 M[2:0]=001，Master SPI。U9 为 W25Q128JWSIQ，1.8 V，128 Mbit。Y11 经 R43 送 CCLK。AA12 为片选，AD11、AC12、AC11、AE11 为 D0～3。按 [UG570](https://docs.amd.com/r/en-US/ug570-ultrascale-configuration/Configuration-Pin-Definitions) 核对复用、配置速率和上电状态。容量、加载时间和镜像完整性未实测|
|TP1|按 1～12 顺序为 1.8 V 参考、地、TCK、地、TMS、地、TDI、TDO、PROGRAM_B、DONE、INIT_B、地。用 1.8 V 调试器和弹针夹具，禁止由调试器反向供电|
|插槽与数字域|Quad 224 接 PCIe RX/TX 四对各四路，AB7/AB6 接主机 100 MHz。PERST_N 经 U15 至 AF17，断言复位及跨域释放需单独实现。E12 读 DIG_PG（含 [U25](../entry.md) 两路开漏故障，只能判合并状态），F13 读 ANA_PG，D14 控模拟启动，C12 控低有效总线使能|
|时钟与增益|U17 驱动 HMC7044B，U18 驱动 HMC625B 并回送 PLL2_LOCK。D13 经 R65 到 SYSREF_REQ，需核对 GPIO4 电平、关断钳位与模式。Y18 读 LNB 锁定。LO 锁定不可代替 25 MHz 参考有效检测|
|ADC 与同步|U16 驱动 AD9699。U16～U18 三片 [SN74AXC4T774](https://www.ti.com/lit/ds/symlink/sn74axc4t774.pdf#page=3) 共用低有效使能。传输前先配置片选、时钟空闲态、PDWN 和方向。F_ADC_WRITE 或 F_CLK_WRITE 为高时写，读数据前先将 FPGA 输出设为高阻再转向，禁止两端争用|
|[扩展自检](../auxiliary.md)|U20 接收增益移位回读。U21 独立使能，四路可逆控制 ADC 复用脚。U22 回读时钟相位状态。U6.H9、J9 驱动同步与睡眠，默认均低。新增 13 项板级端口仍须接入 FPGA 顶层|
|采集|Quad 225 由 Y2/Y1、V2/V1 接收两路，V7/V6 为 184.375 MHz 参考。AC19/AD19 接 SYSREF，Y17/AA17 输出 SYNCB。参考 [UG576](https://docs.amd.com/api/khub/documents/X8hVhAx~JVBkxiZRAjsdRg/content) 和 [PG213](https://docs.amd.com/r/en-US/pg213-pcie4-ultrascale-plus/Artix-UltraScale-Devices-Available-GT-Quads) 核验 PLL、时钟区域和可用通道|

J9 新端口名 F_CLK_WAKE，复位值及异常退出值均为 0。PUDC_B 接 V1V8_IO，配置期由外置 R90 保持 U24 输入低。硬件控制器必须在[休眠清单](../clock.md#gpio3-上电休眠)完成后才请求高。禁止沿用原同名直连的电平约定。J9 没有 U5.62 反馈通路，仿真或读取输出锁存器不能代替探测引脚。

U6 有 396 个联网球，包含 219 个接地和固定低电平、89 个电源及参考或固定高电平、13 个专用配置调试和 75 个 XDC 端口。剩余 280 球为 76 个 NC、177 个未用 I/O、24 个未用发送/参考引脚和 3 个未用 VREF。未装外部温度监控 IC，按 [UG575](https://docs.amd.com/api/khub/documents/GnuVZDIoTcrlIuu8Aok5XQ/content#page=32) 将专用 DXN、DXP 两球接地。12 个永久闲置 RX 球已接地。见[配置和复用边界](pins.md)和 [U6.csv](U6.csv)。闲置普通用户引脚请求 Pullnone。专用配置、SYSMON、保留脚和 GT 分开审核，不能靠该选项处理。W11 接地，W9 拉高，POR_OVERRIDE 与 VBATT 接地。需用对应速度级库核对每球属性和未用终端。禁止将所有空脚统一接地。

U6.K10 以 SEL_LNB 连接 U23，Bank 66 另有 12 个 1.8 V GPIO 通到 J7，见[逐针表](../expansion.csv)。这些引脚已进入 XDC，尚无顶层驱动。配置与复位时 J7 应保持高阻。下文为 LNB 单子带。四子带须重配 JESD、时钟、约束、打包与 DMA，见[时钟与数据表](../multiband.md)。

## 启动控制

[no_std Rust](../../../../firmware/src/ifd_boot.rs) 输出 4096 × 10 位表。地址高三位为上一相位，低九位依次为 bit0 请求、bit1 数字 PG、bit2 模拟 PG、bit3 参考合格、bit4 时钟及增益配置回读正确、bit5 ADC 回读正确、bit6 JESD 对齐有效、bit7 DMA 就绪、bit8 故障。输入须先同步、限定稳定时间、按本轮请求清除旧确认。未验证的条件不允许置位。每拍最多前进一级。

|相位|进入条件|动作|
|---|---|---|
|0|干净停机|模拟关闭，控制隔离|
|1|主机请求且数字供电合格|打开模拟供电，等待 ANA_PG|
|2|模拟供电合格|继续隔离，等待参考|
|3|参考合格|允许时钟及最大衰减配置，保持 ADC 休眠|
|4|时钟回读、PLL 和增益合格|启动 ADC 配置和回读|
|5|ADC 配置合格|申请 SYSREF、链路对齐，等待 DMA|
|6|所有八个低位均为 1|仅允许写诊断 FIFO|
|7|故障或已承诺条件丢失|记录故障，撤销模拟使能，隔离控制。请求和故障同时清零才可再次启动|

字位 2:0 为下一相位，3 为模拟使能，4 为低有效 OE 引脚的输出电平，5～9 依次请求时钟设置、ADC 设置、同步、诊断写入、故障。请求为保持电平，不可按每拍重复写 SPI。链路溢出、超时、PERST、失锁或切换预置须终止记录。断电、配置未完成或时钟停振时的硬件保护须独立于同步 ROM。

```text
./target/release/ifd-boot
vivado -mode batch -source hardware/ifd/adi/fpga/project.tcl -tclargs data/derived/ifd-vivado-001
```

第一条只输出 COE 文本。只读 MCP `lnb_ifd_boot` 输入 `{"steps":[3,7,15,31,63,127,255,247,255,0]}`，输出 trace 为 [25,26,43,76,141,141,270,535,535,16]。该例在传输时撤销参考，恢复后仍保持故障。hardware_run、stream_authorized、manufacturing_released 均为 false。

第二条需要已授权的 Vivado 和全新输出目录。先运行仓库的 `python tests/verify.py`，核对 `target/verified.json` 的版本及 ifd-boot、ifd-sdr 散列。脚本读取已验证的 Rust 工具，避免另起 Cargo 缓存。输出目录后可加 `1`、`2` 或 `4` 指定 DDC 数量，默认 1。工程脚本生成 BRAM 状态反馈子图，并分别申请 [PG242](https://docs.amd.com/r/4.2-English/pg242-jesd204c/User-Parameters) 8b/10b 接收、[PG198](https://docs.amd.com/r/en-US/pg198-jesd204-phy/User-Parameters) PHY、AXI GPIO、异步 FIFO、位宽转换和 [PG195](https://docs.amd.com/r/en-US/pg195-pcie-dma/Basic-Tab) XDMA。IP 名称、参数或回读不匹配须停下复核。Tcl 离线检查仅验证语法完整性和参数清单。

## 数据通道与回压

[SLIF 3 诊断链路](../../sdr/interface.md#slif-3-多子带诊断)按同一工程的静态配置构建。单、双带使用 7.375 Gb/s 和 184.375 MHz，时钟约束为 5.423728814 ns。四带使用 9.833333333 Gb/s 和 245.833333333 MHz，约束 4.067796610 ns。生成目录只加载一份对应 XDC，源文件保持单带默认值。四带 BD 接口频率取整数 245833333 Hz，计时和速率仍用精确分数。GT 参数、PLL 可实现性及回读值须由真实目录和实现报告确认。版本不符或目录不能接受参数时停止。

|模式|RX 至 DMA 的顺序|FIFO|含头 GB/s|1 GiB 环预算|
|---|---|---:|---:|---:|
|单、双带|先跨域，DMA 域 64 转 128，再重排|4096 × 8 B|1.476440|0.727 s|
|四带|RX 域先 64 转 128，再跨域，DMA 域重排|4096 × 16 B|1.968587|0.545 s|

两种拓扑的输出均经 [PG085](https://docs.amd.com/r/en-US/axi4stream_infrastructure/Stream-Splitting-Options) 的 AXI4-Stream 字节映射，使用 Rust `ifd-sdr remap` 产生的高位优先连接表。每块 RX 8192 拍，最后一拍 TLAST，输出 4096 拍。前级须在帧首对齐后开始计数并锁存时间戳，不能让不可回压的 ADC 静默跳样。采样时钟停止时 DMA 域仍须独立报告失效。

四带如果仍按窄字跨域，每块 8192 拍加 4 拍头需约 98.38% 的 250 MHz 周期。改用宽字跨域后为 4096 加 4 拍，约 49.21%。模型按写先于读、无隐藏缓存、每块提交暂停四拍。8 块试验中 DMA 首次停读 30 µs 的峰值为 3688 个宽字，34 µs 时下一个宽字溢出。模型未计 BRAM 使用、FIFO 有效深度折减、同步延迟或链路停顿。需核查连续输入时转换器 TREADY、复位和跨域状态。四带持续落盘目标提高至至少 2.4 GB/s，单带的 1.8 GB/s 验收不足以覆盖四带。

### 单带基线

64 位 × 184.375 MHz 恰好承载每秒 368750000 对 I/Q。跨域前只发送载荷，8192 个 64 位字组成一块，末字置 TLAST。计数与状态另需握手跨域。在 pack_dma 后按 250 MHz 目标、128 位数据宽度核算，每块 4096 拍载荷，另预留 4 拍提交 64 字节块头。保证主机可见的载荷先完成，再提交对应的头。磁盘布局保持头在前。此为接口约定，顶层及 DMA 写入顺序尚未实现。

[回压测试](../../../../tests/test_ifd_boot.py)每个接收时钟产生一个窄字，DMA 域每拍最多读一个窄字，每块末尾暂停四拍模拟独立提交。空 FIFO 起步，不计隐藏缓存，保守地先写后读。8 块测试中，入口停读 0 和 20 µs 时最大占用为 4 和 3689 个窄字，均能排空。停读 24 µs 时第 4097 个字无法接收。该模型不覆盖真实 CDC 同步延时、主机调度或 XDMA 效率。应独立锁存溢出并终止本轮。

见[单轮诊断监测](../../../../docs/verification.md#单轮诊断联检)及[联合回归](../../sdr/validation.md#adi-主版联合回归)。原始启动 ROM 保持不变，监控与失效处理目前是 Rust 离线参考。

## 仍须集成的硬件

- XDMA 的时钟和复位必须独立于模拟链，枚举后才允许请求模拟供电。需实现 BAR 寄存器、控制总线仲裁、SPI 读回、丢钟检测、状态同步、超时、故障捕获及安全关闭逻辑。不能硬接为合格。
- JESD 需完成 GTH 实例和引脚绑定、Subclass 1 参数、ILAS 核对、测试码、位序、过量程位、SYSREF 窗口及可重复延迟验证。U2 在片内完成八抽一。64 位总线每拍两对 I/Q，184.375 MHz，对应 1.475 GB/s。4096 × 8 B 仅缓冲约 22.2 µs，DMA 回压必须计丢块和分段。128 位 250 MHz 为接口目标，不能当作 PCIe 实际吞吐。
- 尚缺板级顶层、[SLIF 2 与 3](../../sdr/interface.md) 硬件组帧、样本计数、跨域、DMA 描述符与 Windows/Linux 驱动联调。须分别验证 PCIe 链路、ADC 测试码和 LNB 联合回放。25 MHz 共参考无法提供统一绝对时刻。
- XDC 只定义球位、电气类型、主参考和配置意图。需在真实 IP 版本中完成复位释放、I/O 延时、生成时钟、跨域、放置与布线、DRC、CDC、时序和功耗报告。不得以全局假路径掩盖时序问题。
