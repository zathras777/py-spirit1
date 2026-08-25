from enum import IntEnum


class Spirit1Registers(IntEnum):
    ANA_FUNC_CONF = 0x01
    # Backward-compatible short name used by the radio API.
    ANA = ANA_FUNC_CONF

    GPIO3_CONF = 0x02
    GPIO2_CONF = 0x03
    GPIO1_CONF = 0x04
    GPIO0_CONF = 0x05

    MCU_CK_CONF = 0x06

    IF_OFFSET_ANA = 0x07  # Analog intermediate offset

    SYNT_3 = 0x08  # PLL Programmable Divider
    SYNT_2 = 0x09  # PLL Programmable Divider
    SYNT_1 = 0x0A  # PLL Programmable Divider
    SYNT_0 = 0x0B  # PLL Programmable Divider

    CHANNEL_SPACE_FACTOR = 0x0C  # Factored channel space
    IF_OFFSET_DIG = 0x0D  # Digital intermediate offset

    FC_OFFSET_HI = 0x0E
    FC_OFFSET_LO = 0x0F

    PA_POWER_8 = 0x10
    PA_POWER_7 = 0x11
    PA_POWER_6 = 0x12
    PA_POWER_5 = 0x13
    PA_POWER_4 = 0x14
    PA_POWER_3 = 0x15
    PA_POWER_2 = 0x16
    PA_POWER_1 = 0x17
    PA_POWER_0 = 0x18

    MOD1 = 0x1A
    MOD0 = 0x1B

    FDEV0 = 0x1C
    CHFLT = 0x1D  # Channel Filter

    AFC_2 = 0x1E
    AFC_1 = 0x1F
    AFC_0 = 0x20

    RSSI_FLT = 0x21
    RSSI_TH = 0x22

    CLOCKREC = 0x23

    AGCCTRL_2 = 0x24
    AGCCTRL_1 = 0x25
    AGCCTRL_0 = 0x26

    ANT_SELECT_CONF = 0x27

    PKTCTRL_4 = 0x30
    PKTCTRL_3 = 0x31
    PKTCTRL_2 = 0x32
    PKTCTRL_1 = 0x33

    PKTLEN_1 = 0x34
    PKTLEN_0 = 0x35

    SYNC_4 = 0x36
    SYNC_3 = 0x37
    SYNC_2 = 0x38
    SYNC_1 = 0x39

    QI = 0x3A  # SQI & PQI
    # MBUS
    MBUS_PRMBLE = 0x3B
    MBUS_PSTMBL = 0x3C
    MBUS_CTRL = 0x3D
    # FIFO Config
    FIFO_CONFIG_3 = 0x3E
    FIFO_CONFIG_2 = 0x3F
    FIFO_CONFIG_1 = 0x40
    FIFO_CONFIG_0 = 0x41
    # Filtering
    PCKT_FLT_GOALS_12 = 0x42
    PCKT_FLT_GOALS_11 = 0x43
    PCKT_FLT_GOALS_10 = 0x44
    PCKT_FLT_GOALS_9 = 0x45
    PCKT_FLT_GOALS_8 = 0x46
    PCKT_FLT_GOALS_7 = 0x47
    PCKT_FLT_GOALS_6 = 0x48
    PCKT_FLT_GOALS_5 = 0x49
    PCKT_FLT_GOALS_4 = 0x4A
    PCKT_FLT_GOALS_3 = 0x4B
    PCKT_FLT_GOALS_2 = 0x4C
    PCKT_FLT_GOALS_1 = 0x4D
    PCKT_FLT_GOALS_0 = 0x4E
    PCKT_FLT_OPTIONS = 0x4F

    PROTOCOL_2 = 0x50
    PROTOCOL_1 = 0x51
    PROTOCOL_0 = 0x52

    TIMERS_5 = 0x53  # RX_TIMEOUT_PRESCALER
    TIMERS_4 = 0x54  # RX_TIMEOUT_COUNTER
    TIMERS_3 = 0x55  # LDC_PRESCALER
    TIMERS_2 = 0x56  # LDC_COUNTER
    TIMERS_1 = 0x57  # LDC_RELOAD_PRESCALER
    TIMERS_0 = 0x58  # LDC_RELOAD_COUNTER

    CSMA_CONFIG_3 = 0x64
    CSMA_CONFIG_2 = 0x65
    CSMA_CONFIG_1 = 0x66
    CSMA_CONFIG_0 = 0x67

    TX_CTRL_3 = 0x68
    TX_CTRL_2 = 0x69
    TX_CTRL_1 = 0x6A
    TX_CTRL_0 = 0x6B

    CHANNEL_NUMBER = 0x6C  # Channel number

    RCO_VCO_CALIBR_IN1 = 0x6E  # VCO Tx calibration input
    RCO_VCO_CALIBR_IN0 = 0x6F  # VCO Rx calibration input

    # AES Key
    AES_KEY_IN_15 = 0x70
    AES_KEY_IN_14 = 0x71
    AES_KEY_IN_13 = 0x72
    AES_KEY_IN_12 = 0x73
    AES_KEY_IN_11 = 0x74
    AES_KEY_IN_10 = 0x75
    AES_KEY_IN_9 = 0x76
    AES_KEY_IN_8 = 0x77
    AES_KEY_IN_7 = 0x78
    AES_KEY_IN_6 = 0x79
    AES_KEY_IN_5 = 0x7A
    AES_KEY_IN_4 = 0x7B
    AES_KEY_IN_3 = 0x7C
    AES_KEY_IN_2 = 0x7D
    AES_KEY_IN_1 = 0x7E
    AES_KEY_IN_0 = 0x7F

    IRQ_MASK_3 = 0x90
    IRQ_MASK_2 = 0x91
    IRQ_MASK_1 = 0x92
    IRQ_MASK_0 = 0x93

    IQC_1 = 0x99  # Undocumented
    IQC_0 = 0x9A  # Undocumented

    SYNTH_CONFIG_HI = 0x9E
    SYNTH_CONFIG_LO = 0x9F

    VCO_CONFIG = 0xA1  # VCO Configuration

    DEM_CONFIG = 0xA3

    PM_CONFIG_2 = 0xA4
    PM_CONFIG_1 = 0xA5
    PM_CONFIG_0 = 0xA6

    XO_RCO_CONFIG = 0xA7

    XO_RCO_TEST = 0xB4

    MC_STATE_1 = 0xC0
    MC_STATE_0 = 0xC1

    TX_PCKT_INFO = 0xC2
    RX_PCKT_INFO = 0xC3

    AFC_CORR = 0xC4

    LINK_QUALIF_2 = 0xC5
    LINK_QUALIF_1 = 0xC6
    LINK_QUALIF_0 = 0xC7

    RSSI_LEVEL = 0xC8  # RSSI of received packet

    RX_PKT_LEN_HI = 0xC9
    RX_PKT_LEN_LO = 0xCA

    CRC_FIELD_2 = 0xCB  # CRC Field of received packet, byte 2
    CRC_FIELD_1 = 0xCC  # CRC Field of received packet, byte 1
    CRC_FIELD_0 = 0xCD  # CRC Field of received packet, byte 0

    RX_CTRL_FIELD_3 = 0xCE  # RX Control Data Byte 0
    RX_CTRL_FIELD_2 = 0xCF  # RX Control Data Byte 1
    RX_CTRL_FIELD_1 = 0xD0  # RX Control Data Byte 2
    RX_CTRL_FIELD_0 = 0xD1  # RX Control Data Byte 3

    RX_ADDRESS_1 = 0xD2  # RX Source Address
    RX_ADDRESS_0 = 0xD3  # RX Destination Address

    AES_DATA_OUT_15 = 0xD4
    AES_DATA_OUT_14 = 0xD5
    AES_DATA_OUT_13 = 0xD6
    AES_DATA_OUT_12 = 0xD7
    AES_DATA_OUT_11 = 0xD8
    AES_DATA_OUT_10 = 0xD9
    AES_DATA_OUT_9 = 0xDA
    AES_DATA_OUT_8 = 0xDB
    AES_DATA_OUT_7 = 0xDC
    AES_DATA_OUT_6 = 0xDD
    AES_DATA_OUT_5 = 0xDE
    AES_DATA_OUT_4 = 0xDF
    AES_DATA_OUT_3 = 0xE0
    AES_DATA_OUT_2 = 0xE1
    AES_DATA_OUT_1 = 0xE2
    AES_DATA_OUT_0 = 0xE3

    RCO_VCO_CALIBR_OUT1 = 0xE4
    RCO_VCO_CALIBR_OUT0 = 0xE5  # RCO/VCO Calibration output

    LINEAR_FIFO_STATUS_1 = 0xE6  # TX FIFO
    LINEAR_FIFO_STATUS_0 = 0xE7  # RX FIFO

    DEVICE_INFO_1 = 0xF0  # Device part number
    DEVICE_INFO_0 = 0xF1  # Device versoin number

    IRQ_STATUS_3 = 0xFA
    IRQ_STATUS_2 = 0xFB
    IRQ_STATUS_1 = 0xFC
    IRQ_STATUS_0 = 0xFD
