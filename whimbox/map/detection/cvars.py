MAP_NAME_UNSUPPORTED = "unsupported"
MAP_NAME_MIRALAND = "miraland"
MAP_NAME_STARSEA = "starsea"
# MAP_NAME_WISHFIELD = "wishfield"
# MAP_NAME_ITZALAN = "itzalan"
MAP_NAME_FIREWORK = "firework"  # 花焰群岛
MAP_NAME_SERENITY = "serenity"  # 无忧岛
MAP_NAME_SERNITY = MAP_NAME_SERENITY
MAP_NAME_DANQING = "danqing"    # 丹青屿
MAP_NAME_WANXIANG = "wanxiang"  # 万相境
MAP_NAME_HOME = "home"
REGION_NAME_HOME = "家园"

REGION_NAME_TO_MAP_NAME_DICT = {
    MAP_NAME_MIRALAND: [
        "奇迹大陆", "心愿原野", "伊赞之土",
        "纪念山地", "花愿镇", "微风绿野", "小石树田村", "石树田无人区", "祈愿树林",
        "巨木之森", "伊地峡谷", "蜗牛城", "埋骨地", "磐城",
        "蜗牛城壳顶", "菇菇聚落", "母菇林地", "壳壳岛", "巨藤林地", "巨兽堡垒",
        "遗忘旧街", "叶子河", "陶罐村", "巨人墓园", "安眠之林", "古木荫地",
        "巨森码头", "帕克亚湖心岛", "巨兽观测点", "岩村遗址", "巨人哨所遗址",
        "蜗牛农场", "蜗牛城瀑布",
        "西西亚", "西西亚城", "茜尔梅斯", "茜尔梅斯·浊息之沼", "浊息之沼",
        "珀索德菈湾", "瓦芙洛尔村", "白日梦艺术之家", "女王十字中央车站",
        "西西亚艺术学院", "瑟薇兰庭园", "柯尔蒂河", "勒芙莱艺术博物馆",
        "复调环岛", "艾图瓦勒街区", "银岸沙滩", "瑟希莉尔广场", "乐佳朵街区",
        "佩黎赫步行街", "爱可拉音乐厅", "蒙克莱坡地", "萨凡特广场", "瑰庭南岸",
        "丽维埃拉街", "里耶颂大桥", "阿蕾格斯岛", "右岸蓝调街区", "蒂多尼村",
        "迷岸雾林", "浊息之沼观测站", "浊息之沼晶石矿洞", "迷失之冠", "晦水浅泽",
        "表达之冠", "创想之地", "神思博艺馆", "颂歌圣厅废墟", "旧轨安睡地",
        "原质炼金工坊", "溯生炼金院", "露珀之家", "创造之冠", "淬心试炼台",
        "美学之树", "澄净之冠", "生机温室", "静祷麦丘", "拾星滩", "瓦蕾尔大酒店",
        "启思广场", "甘露苗圃", "圣律之冠", "坠星之地", "残光之冠", "灰幕庄园",
    ],
    MAP_NAME_STARSEA: ["星海"],
    MAP_NAME_FIREWORK: ["花焰群岛", "焰心岛", "焰光森林", "澄净湖", "聆风高地", "月角遗迹区", "遗迹群岛"],
    MAP_NAME_SERENITY: ["无忧岛", "布灵村", "布露村", "虹彩湖", "布露村郊外", "旧迹之地"],
    MAP_NAME_DANQING: ["丹青屿", "奉龙塔", "墨缘乡", "栖龙峰", "竹林", "芦花水畔", "洗墨涧"],
    MAP_NAME_WANXIANG: [
        "万相境", "彩靥城", "彩靥城集市", "九华监", "彩靥城近郊", "迷花甸",
        "悲木空鸣地", "深谷幽泉", "万乐之飨", "彩乐轩", "忘忧楼", "连廊水榭",
        "九华阙",
    ],
}

UNSUPPORTED_REGIN_LIST = ["蜗牛城", "花焰群岛", "无忧岛", "丹青屿"]

GAMELOC_TO_PNGMAP_SCALE = 2/90
GAMELOC_TO_PNGMAP_OFFSET_DICT = {
    MAP_NAME_MIRALAND: (20819, 21099),
    MAP_NAME_STARSEA: (2448, 1051),
    MAP_NAME_HOME: (1989, 1243),
    MAP_NAME_WANXIANG: (1950, 987),
}

# 预计最大移动速度
MOVE_SPEED = 100

# Magic numbers for 1920x1080 desktop
MINIMAP_CENTER = (79 + 102, 20 + 102)
MINIMAP_RADIUS = 102
MINIMAP_POSITION_RADIUS = 100
MINIMAP_POSITION_SCALE_DICT = {
    MAP_NAME_MIRALAND: 0.98,
    MAP_NAME_STARSEA: 0.8,
    MAP_NAME_HOME: 0.8,
    MAP_NAME_WANXIANG: 0.8,
    MAP_NAME_FIREWORK: 0.8,
    MAP_NAME_SERENITY: 0.8,
    MAP_NAME_DANQING: 0.8,
}

# Downscale png map and minimap for faster run
POSITION_SEARCH_SCALE = 0.5
# Search the area that is 1.3x minimap
POSITION_SEARCH_RADIUS = 1.3
# Can't figure out why but the result_of_0.5_lookup_scale + 0.5 ~= result_of_1.0_lookup_scale
POSITION_MOVE = (0.5, 0.5)

DIRECTION_SIMILARITY_COLOR = (155, 255, 255)
# Radius to search direction arrow, about 15px
DIRECTION_RADIUS = 13
# Downscale direction arrows for faster run
DIRECTION_SEARCH_SCALE = 0.5
# Scale to png
DIRECTION_ROTATION_SCALE = 1.0

# Downscale png map to run faster
BIGMAP_SEARCH_SCALE = 0.125
# Magic number that resize a 1920*1080 screenshot to luma_05x_png
BIGMAP_POSITION_SCALE_DICT = {
    MAP_NAME_MIRALAND: 0.637,
    MAP_NAME_STARSEA: 0.62,
    MAP_NAME_HOME: 0.61,
    MAP_NAME_WANXIANG: 0.621,
    MAP_NAME_FIREWORK: 0.62,
    MAP_NAME_SERENITY: 0.62,
    MAP_NAME_DANQING: 0.62,
}
