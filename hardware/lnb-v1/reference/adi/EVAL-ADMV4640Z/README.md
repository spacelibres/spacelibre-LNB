# ADI EVAL-ADMV4640Z 官方参考资料

[ADI 下载页](https://www.analog.com/en/resources/evaluation-hardware-and-software/evaluation-boards-kits/eval-admv4640.html) · [原始 ZIP](https://www.analog.com/media/en/technical-documentation/evaluation-documentation/gerber-files/admv4640_gerber.zip) · [文件来源、大小与本地 SHA-256](manifest.csv)

下载于 2026-12-25。解压目录 fab 保持原包文件名及字节，22 项 CRC 和逐文件比较通过。板名 08_047866c，制造图号 09-047866 Rev C。板图修订与手册修订独立。厂商资料仅作本机设计参考，禁止当成 V1 制造数据。

|资料|查看位置|
|---|---|
|原理图和用料|[UG-1644 Rev A](https://www.analog.com/media/en/technical-documentation/user-guides/eval-admv4640-ug-1644.pdf)，第 7、8 页图 9、10，第 9 页 BOM|
|芯片|[ADMV4640 Rev B](https://www.analog.com/media/en/technical-documentation/data-sheets/admv4640.pdf)，第 22 页锁定检测，第 30～31、35 页寄存器|
|机械、工艺|原包内的 `fab/09-047866-01-c.pdf` 和 `fab/Read_Me.1`|
|层叠与加工|fab/l1_primary.art、l2_ground.art、l3_power.art、l4_secondary.art 和 ncdrill-1-4.drl，另有双面阻焊、钢网、丝印、装配图|
|电气比对|原包内的 `fab/08_047866c-ipc356.ipc`|

压缩包未附可编辑的原理图和 PCB 源工程。Gerber 和 IPC 网表不能完整还原设计约束。不要直接导入覆盖 V1。

## 与 V1 的关键差异

- 官方测试采用外部 25 MHz、3 dBm 参考，配合 SDP-S 和 ACE。V1 使用板载 G1、U5 与外送缓冲 U19。保留 25 MHz 频率不能证明 U2 参考脚的幅度、抖动和锁定时间相同。验收须测 U2 端并验证 J4 时钟开关的影响。
- 官方 BOM 的 U3～U5 为 ADM7170ACPZ-3.3-R7。V1 还须处理 Type-C 授权、前置 ADL8107、控制器及 USB 使能。独立保护由外部台架提供。三颗 LDO 不能覆盖这些额外功能。
- UG-1644 第 9 页 R6 文字列作 402 kΩ，但给出的 [Panasonic ERJ2RKF4020X](https://industrial.panasonic.com/ww/products/pt/general-purpose-chip-resistors/models/ERJ2RKF4020X) 为 402 Ω。按图 9 和料号核对，V1 R6 保持 402 Ω。位号不可跨板直接套用。
