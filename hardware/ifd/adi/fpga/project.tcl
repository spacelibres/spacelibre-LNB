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
# Static builds only. J1 and J4 use the same physical ADC. Keep the exact
# 2950000000 / divider timebase outside Vivado's integer-Hz BD metadata.
set bands 1
if {[llength $argv] == 2} {set bands [lindex $argv 1]}
if {$bands ni {1 2 4}} {error "Expected 1, 2 or 4 DDCs"}
set interface_clocks {rx 184375000 S_AXIS_0 dma 250000000 M_AXIS_0}
set period 5.423728814
if {$bands == 4} {
    set period 4.067796610
    lset interface_clocks 1 245833333
    lassign [lindex $ip_plan 2] ip instance gt
    if {$instance ne "jesd_gt"} {error "Unexpected IP list"}
    foreach key {GT_Line_Rate RX_GT_Line_Rate} {dict set gt $key 9.833333333}
    foreach key {GT_REFCLK_FREQ RX_GT_REFCLK_FREQ} {dict set gt $key 245.833333333}
    lset ip_plan 2 2 $gt
    lassign [lindex $ip_plan 3] ip instance fifo
    if {$instance ne "samples_cdc"} {error "Unexpected FIFO definition"}
    dict set fifo TDATA_NUM_BYTES 16
    lset ip_plan 3 2 $fifo
}
proc wire_payload {bands} {
    if {$bands == 4} {
        make_bd_intf_pins_external [get_bd_intf_pins pack_dma/S_AXIS]
        connect_bd_intf_net [get_bd_intf_pins pack_dma/M_AXIS] [get_bd_intf_pins samples_cdc/S_AXIS]
        connect_bd_intf_net [get_bd_intf_pins samples_cdc/M_AXIS] [get_bd_intf_pins order_iq/S_AXIS]
    } else {
        make_bd_intf_pins_external [get_bd_intf_pins samples_cdc/S_AXIS]
        connect_bd_intf_net [get_bd_intf_pins samples_cdc/M_AXIS] [get_bd_intf_pins pack_dma/S_AXIS]
        connect_bd_intf_net [get_bd_intf_pins pack_dma/M_AXIS] [get_bd_intf_pins order_iq/S_AXIS]
    }
    make_bd_intf_pins_external [get_bd_intf_pins order_iq/M_AXIS]
}
proc wire_domains {bands} {
    set pack_clock [expr {$bands == 4 ? "rx" : "dma"}]
    connect_bd_net [get_bd_ports ${pack_clock}_clk] [get_bd_pins pack_dma/aclk]
    connect_bd_net [get_bd_ports ${pack_clock}_resetn] [get_bd_pins pack_dma/aresetn]
    connect_bd_net [get_bd_ports rx_clk] [get_bd_pins samples_cdc/s_axis_aclk]
    connect_bd_net [get_bd_ports rx_resetn] [get_bd_pins samples_cdc/s_axis_aresetn]
    connect_bd_net [get_bd_ports dma_clk] [get_bd_pins samples_cdc/m_axis_aclk] [get_bd_pins order_iq/aclk]
    connect_bd_net [get_bd_ports dma_resetn] [get_bd_pins order_iq/aresetn]
    if {[llength [get_bd_pins -quiet samples_cdc/m_axis_aresetn]]} {
        connect_bd_net [get_bd_ports dma_resetn] [get_bd_pins samples_cdc/m_axis_aresetn]
    }
}
proc clock_constraints {here period} {
    set f [open [file join $here board.xdc] r]
    set xdc [read $f]
    close $f
    if {[regsub -all {jesd_ref -period [0-9.]+ } $xdc "jesd_ref -period $period " out] != 1} {
        error "Expected one GT reference constraint"
    }
    return $out
}
proc byte_map {tool bands version} {
    set report [exec $tool remap $bands]
    if {![regexp {"version":"([0-9.]+)"} $report -> compiled] || $compiled ne $version ||
        ![regexp {"tdata":"([a-z0-9,\[\]:]+)"} $report -> mapping] ||
        [llength [lsort -unique [split $mapping ,]]] != 16} {error "Invalid or stale Rust byte map"}
    return $mapping
}
if {[llength $argv] ni {1 2}} {error "Specify a fresh output directory and optional DDC count"}
set out [file normalize [lindex $argv 0]]
if {[file exists $out]} {error "Refusing to overwrite an existing build"}
if {[llength [get_parts -quiet $part]] != 1} {error "Install the exact AU15P part first"}
set suffix [expr {$::tcl_platform(platform) eq "windows" ? ".exe" : ""}]
set tools [file join $repo target release]
set manifest [open [file join $repo Cargo.toml] r]
set package [read $manifest]
close $manifest
if {![regexp -line {^version = "([0-9.]+)"} $package -> version]} {error "Missing package version"}
set mapping [byte_map [file join $tools ifd-sdr$suffix] $bands $version]
set constraints [clock_constraints $here $period]
file mkdir $out
create_project ifd $out -part $part
set rom_file [file join $out control.coe]
exec [file join $tools ifd-boot$suffix] > $rom_file
set selected_xdc [file join $out board-${bands}ddc.xdc]
set f [open $selected_xdc {WRONLY CREAT EXCL}]
puts -nonewline $f $constraints
close $f
add_files -fileset constrs_1 -norecurse $selected_xdc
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

# Payload only. Require both RX lanes aligned on byte zero at block start.
# Before S_AXIS: account for loss, set TLAST every 8192 beats, and capture
# metadata in a separate CDC path. After pack_dma: commit the 64 B header
# at 250 MHz only after the associated 65536 B payload completes.
create_bd_design ifd_transport
foreach row $ip_plan {
    lassign $row ip instance cfg
    if {$instance in {samples_cdc pack_dma}} {block $ip $instance $cfg}
}
block axis_subset_converter order_iq {
    S_TDATA_NUM_BYTES 16 M_TDATA_NUM_BYTES 16 S_HAS_TLAST 1 M_HAS_TLAST 1
}
configure_checked [get_bd_cells order_iq] [list TDATA_REMAP $mapping]
wire_payload $bands
foreach {port frequency bus} $interface_clocks {
    set clock [create_bd_port -dir I -type clk ${port}_clk]
    set rst [create_bd_port -dir I -type rst ${port}_resetn]
    set_property CONFIG.POLARITY ACTIVE_LOW $rst
    set_property -dict [list CONFIG.FREQ_HZ $frequency CONFIG.ASSOCIATED_BUSIF $bus \
        CONFIG.ASSOCIATED_RESET ${port}_resetn] $clock
}
wire_domains $bands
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
