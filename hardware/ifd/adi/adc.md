# AD9699 冷启动、同步和双通道核对

本页对应 [U2 的 Rust 离线计划](../../../firmware/src/ifd_adc.rs)、[原理图](review/IFD-ADI.pdf)和[单带字段摘要](registers.csv)。摘要不表示执行顺序。计划没有硬件写入入口，当前禁止用于实板启动。

## 必须由 ADI 澄清的项目

|AD9699 Rev. B|差异|当前处理|
|---|---|---|
|[第 83 页 0x0004](https://www.analog.com/media/en/technical-documentation/data-sheets/ad9699.pdf#page=83)|AD9699 项为 0xDF，复位栏为 0xE2|合成向量采用器件行 0xDF，遇其他值立即拒绝，不自动兼容 0xE2|
|[表 31](https://www.analog.com/media/en/technical-documentation/data-sheets/ad9699.pdf#page=63)和[表 45 末段](https://www.analog.com/media/en/technical-documentation/data-sheets/ad9699.pdf#page=116)|0x1262 清失锁标志的脉冲分别为 0x08 和 0x80|仅在离线计划中采用表 31 整组写序列，禁止依次尝试两个值|

须取得适用于装板芯片型号与步进的 ADI 书面说明或原厂初始化文件，核对只读 ID 和复位实值，并在受控条件下验证失锁、清除与重锁。即使所有离线观测一致，identity_confirmed、reset_values_confirmed、physical_sync_verified 和 hardware_run 仍为 false。

## 从参考到数字输出

1. [供电审查](startup.md)独立于本检查。先停 DMA，关闭采集，最大衰减，结束旧轮次。由 U23 在 J1 的 LNB 和 J4 的外部交流源间二选一。两者均需 J2.18 高阻接收 25 MHz。V1 保持 1975 MHz，2000 MHz 仅为 V2 预留。切源后要复核电平、预选和镜像。不得从切换状态推定 RF 增益或通过带宽。
2. [U5](clock.md)的 PLL2、相位和告警需先通过独立检查。U6 保持 SYNCINB 有效，[U21](auxiliary.md) 的 AUX_OE_N 保持高。先设定片选、时钟、方向与 PDWN 安全状态，再使能共用的 U16～U18。时钟有效后解除 PDWN。U16 的 F_ADC_WRITE 写地址时为高，读数据前先释放 U6 输出，再切到低。须另测换向死区及掉电行为。SPI 字节记录无法证明无争用。
3. 使用 U5 复位释放起算的单调微秒时基。U5 最后一项后至少 5 ms 才读 0x0003、0x000C、0x000D、0x0004、0x0005。检查器件后写 0x0000 = 0x81，软复位后等至少 5 ms，再核对自清位。以 0x0571 = 0x15 停链，0x05B0 = 0xFC 关闭 SERDOUT2±～7±，独立读回。仅 N11/P11、N10/P10 接 U6，N9/P9 至 N4/P4 标在 P1 上。复位期间的输出状态和功耗仍须验证。
4. 检查内部参考、时钟、测试源和辅助口空闲值。0x0040～0x0042 在此阶段应为 3F、00、FF。辅助监视模式的 08、00、FF 必须另行切换。按[带数与频率](multiband.md)写 0x0200、0x0201 和各 DDC 的滤波、48 位调谐字，低字节在前。检验相位偏置为零。0x05B2 = 0x10，0x05BF = 0，保持两条物理通道顺序和极性。
5. 设置 [JESD204B](https://www.analog.com/media/en/technical-documentation/data-sheets/ad9699.pdf#page=105) 的 L=2、K=32、S=1、CS=1、N=15、N′=16、Subclass 1、扰码开启。转换器物理分辨率仍为 14 位。写 0x0573 = 0x40 选择各配置字段求和。写 0x0571 = 0x14 后紧接表 31 的七次写入，不插入读操作。等至少 1 ms，检查 0x056F 掩码 0x88 得 0x80，并回读复位脉冲终值、通道掩码、映射和 FCHK。不得反复清除失锁记录来获得通过。
6. U5 保持两路连续 SYSREF。U2 禁止捕获时清状态，核对 0x012A 为 0。设 0x0121、0x0122 为 0，以 0x0300 = 0x03 令 NCO 等待下一沿，0x0120 = 0x04 选择一次捕获。等至少两个标称周期后写 0x0120 = 0。禁用后核对计数为 1、0x0300 由 03 回到 02、[表 35](https://www.analog.com/media/en/technical-documentation/data-sheets/ad9699.pdf#page=75)的 0x0128 状态和时钟、失锁记录。计数器位宽有限，不能单独证明无绕回或 U6 取到了同一沿。
7. U6 还需验证码组同步、释放 SYNCINB、检查两条链路的第二个多帧、对齐和测试码。仅取[每条通道的 14 个配置字节](https://www.analog.com/en/resources/technical-articles/grasp-the-critical-issues-for-a-functioning-jesd204b-interface.html)，去掉控制字符，按物理通道 0、1 提交。不能调换顺序去匹配。下表给出正常模式下的计算值。

|同源子带数|F、M|每条 Gb/s|等待两个 SYSREF 周期的最小整微秒|FCHK 0、1 十六进制|
|---:|---:|---:|---:|---|
|1|2、2|7.375|1|43、44|
|2|4、4|7.375|2|47、48|
|4|8、8|9.833333…|3|4F、50|

工程选择单寄存器 24 位、1 MHz，每帧至少 24 µs。U5 后 5 ms、PLL 后 1 ms 和自 U5 释放起共 100 ms 的上限均为本项目离线判据。实际计时误差、锁定时间、SPI 瞬时速率和信号质量须另核。[手册](https://www.analog.com/media/en/technical-documentation/data-sheets/ad9699.pdf)的软复位等待独立保留。

## 只读 MCP 与证据

沿用 `lnb_ifd_multiband` 的 source 和 centers_hz。仅填这两项可取得 adc.steps，逐行是操作、地址、掩码、预期值和距上一帧结束的最小等待微秒。0x0128 的掩码为 null，规则为 table35。不能把此表当作观测提交。

- adc_trace 为 1～256 行，每行依次是起始微秒、结束微秒、字符串 r 或 w、整数地址 0～8191、字节 0～255。必须同时输入同次[格式 2 的 clock_trace](clock.md#只读工具)。复位前另有 ramp_trace。startup_match 汇总这四项检查。时间回退、缺项、多项、错序或数值不符会使 adc.trace_ok 为 false，first_failed_index 给出首个不符的零基下标。
- ilas 是两组各 14 个无符号字节。adc.expected_ilas 为期望值，ilas_ok 为比较结果，first_bad_lane_octet 为首个不符的零基通道号和字节序号。结构错误返回 -32602。
- adc.clock_adc_ilas_match 只在三项均匹配时为 true。有一项失败即为 false，缺观测且无失败为 null。调用方须另行证明记录来源、时基、轮次和新鲜度。该字段不置位 ADC_CONFIGURED 或 LINK，不授予采集许可。

切源、失锁、重训或重设 NCO 后须废弃在途数据，重新建立样本零点，检查 SLIF 头、跨域 FIFO、DMA 和主机记录连续性。共享频率不能推出 UTC、载波相位连续或无周跳。[Python 检查](../../../tests/test_ifd_adc.py)使用合成输入。未进行实板启动、Vivado 收敛、眼图、回波、噪声、负载或温升测量。
