# Vivado batch project. Deliberately no flash, bitstream or board connection.
set here [file normalize [file dirname [info script]]]
set repo [file normalize [file join $here ../../../..]]
set part xcau15p-ffvb676-2-i
set ip_plan {
    {xdma endpoint {
        pl_link_cap_max_link_width X4 pl_link_cap_max_link_speed 8.0_GT/s
        xdma_axi_intf AXI_Stream axi_data_width 128_bit axisten_freq 250
        axilite_master_en true xdma_rnum_chnl 1 xdma_wnum_chnl 1
    }}
    {jesd204c jesd_rx {
        C_NODE_IS_TRANSMIT 0 C_LANES 2 C_ENCODING 0 AXICLK_FREQ 100.0
    }}
    {jesd204_phy jesd_gt {
        C_LANES 2 GT_Line_Rate 7.375 GT_REFCLK_FREQ 184.375
        RX_GT_Line_Rate 7.375 RX_GT_REFCLK_FREQ 184.375
        C_PLL_SELECTION 0 RX_PLL_SELECTION 0
    }}
    {axis_data_fifo samples_cdc {
        TDATA_NUM_BYTES 8 IS_ACLK_ASYNC 1 FIFO_DEPTH 4096 HAS_TLAST 1
    }}
    {axis_dwidth_converter pack_dma {
        S_TDATA_NUM_BYTES 8 M_TDATA_NUM_BYTES 16 HAS_TLAST 1
    }}
    {axi_gpio serial_io {
        C_GPIO_WIDTH 16 C_IS_DUAL 1 C_GPIO2_WIDTH 16 C_ALL_INPUTS_2 1
        C_TRI_DEFAULT 0xFFFFFFFF
    }}
}
if {[llength $argv] != 1} {error "Specify a fresh output directory"}
set out [file normalize [lindex $argv 0]]
if {[file exists $out]} {error "Refusing to overwrite an existing build"}
if {[llength [get_parts -quiet $part]] != 1} {error "Install the exact AU15P part first"}
file mkdir $out
create_project ifd $out -part $part
set rom_file [file join $out control.coe]
exec cargo run --manifest-path [file join $repo Cargo.toml] --quiet --locked --bin ifd-boot > $rom_file
add_files -fileset constrs_1 -norecurse [file join $here board.xdc]
# Check available property names, then verify the catalog accepted every selection.
proc configure_checked {obj cfg} {
    set keys [list_property $obj]
    set pairs {}
    foreach {name value} $cfg {
        set key CONFIG.$name
        if {$key ni $keys} {error "Unknown $obj parameter $key"}
        lappend pairs $key $value
    }
    set_property -dict $pairs $obj
    foreach {key value} $pairs {
        set actual [get_property $key $obj]
        if {$actual != $value} {error "$obj $key requested $value, got $actual"}
    }
}
# Standalone, internally connected supervisor. clka clocks all nine qualified
# observations. BRAM is the only state register. Reset overrides its output.
create_bd_design ifd_supervisor
proc block {type name config} {
    set versions [get_ipdefs -quiet xilinx.com:ip:$type:*]
    if {[llength $versions] != 1} {error "Expected one current $type IP definition"}
    set cell [create_bd_cell -type ip -vlnv [lindex $versions 0] $name]
    configure_checked $cell $config
}
block blk_mem_gen control [list Memory_Type Single_Port_ROM Write_Width_A 10 \
    Write_Depth_A 4096 Read_Width_A 10 Enable_A Always_Enabled \
    Register_PortA_Output_of_Memory_Primitives false Use_RSTA_Pin true \
    Output_Reset_Value_A 10 Load_Init_File true Coe_File $rom_file]
block xlslice phase {DIN_WIDTH 10 DIN_FROM 2 DIN_TO 0 DOUT_WIDTH 3}
block xlconcat address {NUM_PORTS 2 IN0_WIDTH 9 IN1_WIDTH 3}
connect_bd_net [create_bd_port -dir I -type clk clk] [get_bd_pins control/clka]
set_property CONFIG.FREQ_HZ 100000000 [get_bd_ports clk]
connect_bd_net [create_bd_port -dir I -type rst reset] [get_bd_pins control/rsta]
set_property CONFIG.POLARITY ACTIVE_HIGH [get_bd_ports reset]
connect_bd_net [create_bd_port -dir I -from 8 -to 0 observations] [get_bd_pins address/In0]
connect_bd_net [get_bd_pins phase/Dout] [get_bd_pins address/In1]
connect_bd_net [get_bd_pins address/dout] [get_bd_pins control/addra]
connect_bd_net [get_bd_pins control/douta] [get_bd_pins phase/Din] \
    [create_bd_port -dir O -from 9 -to 0 action]
validate_bd_design
save_bd_design
generate_target all [get_files ifd_supervisor.bd]

# Payload only: 184.375 MHz x 8 B has no spare cycles for headers.
# Before S_AXIS: account for loss, set TLAST every 8192 beats, and capture
# metadata in a separate CDC path. After pack_dma: commit the 64 B header
# at 250 MHz only after the associated 65536 B payload completes.
create_bd_design ifd_transport
foreach row $ip_plan {
    lassign $row ip instance cfg
    if {$instance in {samples_cdc pack_dma}} {block $ip $instance $cfg}
}
connect_bd_intf_net [get_bd_intf_pins samples_cdc/M_AXIS] [get_bd_intf_pins pack_dma/S_AXIS]
make_bd_intf_pins_external [get_bd_intf_pins samples_cdc/S_AXIS]
make_bd_intf_pins_external [get_bd_intf_pins pack_dma/M_AXIS]
foreach {port frequency bus} {rx 184375000 S_AXIS_0 dma 250000000 M_AXIS_0} {
    set clock [create_bd_port -dir I -type clk ${port}_clk]
    set rst [create_bd_port -dir I -type rst ${port}_resetn]
    set_property CONFIG.POLARITY ACTIVE_LOW $rst
    set_property -dict [list CONFIG.FREQ_HZ $frequency CONFIG.ASSOCIATED_BUSIF $bus \
        CONFIG.ASSOCIATED_RESET ${port}_resetn] $clock
}
connect_bd_net [get_bd_ports rx_clk] [get_bd_pins samples_cdc/s_axis_aclk]
connect_bd_net [get_bd_ports rx_resetn] [get_bd_pins samples_cdc/s_axis_aresetn]
connect_bd_net [get_bd_ports dma_clk] [get_bd_pins samples_cdc/m_axis_aclk] [get_bd_pins pack_dma/aclk]
connect_bd_net [get_bd_ports dma_resetn] [get_bd_pins pack_dma/aresetn]
if {[llength [get_bd_pins -quiet samples_cdc/m_axis_aresetn]]} {
    connect_bd_net [get_bd_ports dma_resetn] [get_bd_pins samples_cdc/m_axis_aresetn]
}
validate_bd_design
save_bd_design
generate_target all [get_files ifd_transport.bd]
foreach row $ip_plan {
    lassign $row ip instance cfg
    if {$instance in {samples_cdc pack_dma}} {continue}
    create_ip -vendor xilinx.com -library ip -name $ip -module_name $instance
    configure_checked [get_ips $instance] $cfg
    generate_target all [get_ips $instance]
}
report_ip_status -file [file join $out ip_status.txt]
puts "IP generation only. No top-level integration or implementation sign-off."
close_project
