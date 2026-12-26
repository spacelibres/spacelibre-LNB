/* STM32U585CI, single image, normal flash alias, TZEN=0. No option bytes.
   The last 8 KiB of SRAM2 and 64 KiB of SRAM3 are deliberately unmapped. */
ENTRY(Reset)
MEMORY
{
  APP    (rx) : ORIGIN = 0x08000000, LENGTH = 1024K
  CORE   (rw) : ORIGIN = 0x20000000, LENGTH = 128K
  HOST   (rw) : ORIGIN = 0x20020000, LENGTH = 32K
  STACK  (rw) : ORIGIN = 0x20028000, LENGTH = 32K
  TIME   (rw) : ORIGIN = 0x20030000, LENGTH = 56K
  EVENTS (rw) : ORIGIN = 0x20040000, LENGTH = 256K
  WORK   (rw) : ORIGIN = 0x20080000, LENGTH = 192K
  LP     (rw) : ORIGIN = 0x28000000, LENGTH = 16K
}
SECTIONS
{
  .vectors : {
    LONG(ORIGIN(STACK) + LENGTH(STACK))
    KEEP(*(.vectors))
  } > APP
  .text : { *(.text .text.*) *(.rodata .rodata.*) . = ALIGN(4); } > APP
  .data : { *(.data .data.*) } > CORE AT> APP
  .bss (NOLOAD) : { *(.bss .bss.*) *(COMMON) } > CORE
  .status (NOLOAD) : { KEEP(*(.a4status)) } > TIME
  .host (NOLOAD) : { *(.a4host) } > HOST
  .events (NOLOAD) : { *(.a4events) } > EVENTS
  .work (NOLOAD) : { *(.a4work) } > WORK
  .lp (NOLOAD) : { *(.a4lp) } > LP
  /DISCARD/ : { *(.ARM.exidx*) *(.ARM.extab*) *(.comment) }
}
ASSERT(SIZEOF(.vectors) == 640, "wrong vector count")
ASSERT(SIZEOF(.data) == 0 && SIZEOF(.bss) == 0, "startup requires explicit initialization")
ASSERT(SIZEOF(.status) == 24, "debug mailbox layout")
