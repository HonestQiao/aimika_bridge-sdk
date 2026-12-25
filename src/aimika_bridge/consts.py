"""各模块共用的常量：按键名、器件地址、各种上限。数值均来自板子实测。"""

BUTTON_ORDER = ("up", "down", "left", "right", "ok", "an3")     # KEYS 位图 bit0–bit5；bit5=AN3(RA1)，AN1(RE3/MCLR) 才是硬件复位键
BUTTON_BITS = {name: 1 << i for i, name in enumerate(BUTTON_ORDER)}

OLED_WIDTH = 128
OLED_HEIGHT = 64
OLED_PAGES = 8

LED_MAX = 1023                 # LED <n>：0 最亮，1023 灭
BUZZER_HZ = (30, 10000)        # SP1 蜂鸣器
SPEAKER_HZ = (490, 10000)      # SP2 扬声器（PWM 时基决定最低 490Hz）
SPEAKER_DUTY_MAX = 10          # 扬声器占空比封顶 10%（U3 功放发热）
MOTOR_MAX_MS = 2000            # 马达单次最长，到点自停
TONE_MAX_MS = 60000
IR_DEVICES = (0x10, 0x38, 0x3C, 0x44, 0x49, 0x50, 0x57, 0x6B, 0x6F)
SRAM_SIZE = 128 * 1024
