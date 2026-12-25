from whimbox.ui.template.img_manager import LOG_WHEN_TRUE, LOG_ALL, LOG_NONE, LOG_WHEN_FALSE, ImgIcon
from whimbox.ui.template.button_manager import Button
from whimbox.ui.template.posi_manager import Area
from whimbox.ui.template.text_manager import Text
from whimbox.common.cvars import *
from whimbox.ui.template.img_manager import GameImg
from whimbox.common.logger import logger
import time

start_time = time.time()
# 很多界面左上角都有的文字标题区域
AreaPageTitleFeature = Area(anchor=ANCHOR_TOP_LEFT)

# 主界面、esc菜单
IconPageMainFeature = ImgIcon(print_log=LOG_NONE, threshold=0.90, gray_limit=(230, 255), anchor=ANCHOR_BOTTOM_LEFT)
IconDungeonFeature = ImgIcon(print_log=LOG_ALL, threshold=0.90, hsv_limit=([80,40,180], [95,105,255]), anchor=ANCHOR_TOP_LEFT)
ButtonDungeonQuitOK = Button(print_log=LOG_ALL, anchor=ANCHOR_CENTER)
AreaUITime = Area(anchor=ANCHOR_TOP_LEFT)
AreaEscEntrances = Area(anchor=ANCHOR_LEFT_CENTER)
# 邮件
ButtonMail = Button(print_log=LOG_WHEN_TRUE, threshold=0.85, gray_limit=(175, 255), anchor=ANCHOR_BOTTOM_LEFT)
AreaMailTitle = Area(bounds=(95, 20, 195, 77), anchor=ANCHOR_TOP_LEFT)
TextMailTitle = Text("邮件", cap_area=AreaMailTitle)
AreaMailEmpty = Area(bounds=(135, 620, 570, 740), anchor=ANCHOR_LEFT_CENTER)
TextMailEmpty = Text("暂无新邮件", cap_area=AreaMailEmpty)
AreaMailClaimAll = Area(bounds=(405, 975, 700, 1065), anchor=ANCHOR_BOTTOM_LEFT)
AreaMailClaimFill = Area(bounds=(450, 1005, 642, 1043), anchor=ANCHOR_BOTTOM_LEFT)
# 设置与兑换码
ButtonSetting = Button(print_log=LOG_WHEN_TRUE, threshold=0.85, gray_limit=(175, 255), anchor=ANCHOR_BOTTOM_LEFT)
AreaSettingTabs = Area(bounds=(450, 10, 1480, 95), anchor=ANCHOR_TOP_CENTER)
AreaSettingOtherLeft = Area(bounds=(300, 180, 630, 820), anchor=ANCHOR_CENTER)
AreaSettingOtherRight = Area(bounds=(1000, 180, 1420, 820), anchor=ANCHOR_CENTER)
AreaRedeemModalTitle = Area(bounds=(780, 310, 1140, 400), anchor=ANCHOR_CENTER)
TextRedeemModalTitle = Text("兑换奖励", cap_area=AreaRedeemModalTitle)
AreaRedeemModalPlaceholder = Area(bounds=(645, 470, 1200, 560), anchor=ANCHOR_CENTER)
AreaRedeemModalUse = Area(bounds=(810, 660, 1110, 750), anchor=ANCHOR_CENTER)
AreaRedeemErrorBand = Area(bounds=(630, 546, 1290, 663), anchor=ANCHOR_CENTER)
AreaRedeemToast = Area(bounds=(510, 82, 1410, 345), anchor=ANCHOR_TOP_CENTER)
AreaRedeemPasteButton = Area(bounds=(1215, 480, 1280, 545), anchor=ANCHOR_CENTER)
AreaRedeemCloseButton = Area(bounds=(1255, 340, 1310, 395), anchor=ANCHOR_CENTER)
# 抽卡特征
IconGachaFeature = ImgIcon(print_log=LOG_NONE, threshold=0.99, anchor=ANCHOR_TOP_RIGHT)
# 登录流程特征
# IconPageLoginFeature = ImgIcon(print_log=LOG_ALL, threshold=0.90, hsv_limit=([0, 0, 220], [179, 50, 255]))
AreaLoginOCR = Area(anchor=ANCHOR_BOTTOM_CENTER)
AreaLaunchButton = Area()
ButtonExit = Button(print_log=LOG_WHEN_TRUE, threshold=0.90, hsv_limit=([0,30,230], [179,60,255]), anchor=ANCHOR_BOTTOM_LEFT)
AreaExitBackLoginButton = Area(anchor=ANCHOR_CENTER)
TextExitBackLoginButton = Text("返回登录", cap_area = AreaExitBackLoginButton)
ButtonExitLogout = Button(print_log=LOG_WHEN_TRUE, threshold=0.90, hsv_limit=([0,0,200], [179,80,255]), anchor=ANCHOR_TOP_RIGHT)
AreaRegisterLoginButton = Area(anchor=ANCHOR_BOTTOM_CENTER)
TextRegisterLoginButton = Text("注册\\登录", cap_area = AreaRegisterLoginButton, print_log=LOG_ALL)
AreaLoginAccountList = Area(anchor=ANCHOR_CENTER)
AreaUnexceptedPopupConfirm = Area(anchor=ANCHOR_CENTER)
TextUnexceptedPopupConfirm = Text("确认", cap_area = AreaUnexceptedPopupConfirm)
ButtonItemExpiredConfirm = Button(print_log=LOG_ALL, anchor=ANCHOR_CENTER)
# 聊天框特征
IconPageChatFeature = ImgIcon(print_log=LOG_WHEN_TRUE, anchor=ANCHOR_BOTTOM_LEFT)
ButtonPageChatClose = Button(print_log=LOG_WHEN_TRUE, anchor=ANCHOR_TOP_LEFT)
# 小月卡特征
IconDailyRewardFeature1 = ImgIcon(print_log=LOG_WHEN_TRUE, threshold=0.90, hsv_limit=([20, 45, 230], [30, 95, 255]), anchor=ANCHOR_CENTER)
IconDailyRewardFeature2 = ImgIcon(print_log=LOG_WHEN_TRUE, threshold=0.99, anchor=ANCHOR_CENTER)


# loading界面
IconUILoading = ImgIcon(print_log=LOG_NONE, threshold=0.995)

# 商城相关
AreaShopMeauList = Area(anchor=ANCHOR_LEFT_CENTER, expand=True)
AreaShopItem = Area(anchor=ANCHOR_LEFT_CENTER, expand=True)

# 大地图相关
IconUIBigmap = ImgIcon(print_log=LOG_NONE, anchor=ANCHOR_BOTTOM_LEFT)
IconUIBigmapJoystick = ImgIcon(print_log=LOG_NONE, anchor=ANCHOR_BOTTOM_LEFT)
IconBigMapSecondScale = ImgIcon(print_log=LOG_NONE, threshold=0.90, gray_limit=(155, 255), anchor=ANCHOR_BOTTOM_LEFT)
IconBigMapThirdScale = ImgIcon(print_log=LOG_NONE, threshold=0.90, gray_limit=(155, 255), anchor=ANCHOR_BOTTOM_LEFT)
IconBigMapMaxScale = ImgIcon(print_log=LOG_NONE, threshold=0.90, gray_limit=(155, 255), anchor=ANCHOR_BOTTOM_LEFT)
IconBigMapSecondScaleJoyStick = ImgIcon(print_log=LOG_NONE, threshold=0.90, gray_limit=(155, 255), anchor=ANCHOR_BOTTOM_LEFT)
IconBigMapThirdScaleJoyStick = ImgIcon(print_log=LOG_NONE, threshold=0.90, gray_limit=(155, 255), anchor=ANCHOR_BOTTOM_LEFT)
IconBigMapMaxScaleJoyStick = ImgIcon(print_log=LOG_NONE, threshold=0.90, gray_limit=(155, 255), anchor=ANCHOR_BOTTOM_LEFT)
IconBigMapFirstScale2 = ImgIcon(print_log=LOG_NONE, threshold=0.90, gray_limit=(155, 255), anchor=ANCHOR_BOTTOM_LEFT)
IconBigMapSecondScale2 = ImgIcon(print_log=LOG_NONE, threshold=0.90, gray_limit=(155, 255), anchor=ANCHOR_BOTTOM_LEFT)
IconBigMapThirdScale2 = ImgIcon(print_log=LOG_NONE, threshold=0.90, gray_limit=(155, 255), anchor=ANCHOR_BOTTOM_LEFT)
IconBigMapFirstScale2JoyStick = ImgIcon(print_log=LOG_NONE, threshold=0.90, gray_limit=(155, 255), anchor=ANCHOR_BOTTOM_LEFT)
IconBigMapSecondScale2JoyStick = ImgIcon(print_log=LOG_NONE, threshold=0.90, gray_limit=(155, 255), anchor=ANCHOR_BOTTOM_LEFT)
IconBigMapThirdScale2JoyStick = ImgIcon(print_log=LOG_NONE, threshold=0.90, gray_limit=(155, 255), anchor=ANCHOR_BOTTOM_LEFT)
ButtonBigMapZoom = Button(print_log=LOG_WHEN_TRUE, anchor=ANCHOR_BOTTOM_LEFT)
AreaBigMapTeleportButton = Area(anchor=ANCHOR_BOTTOM_RIGHT)
AreaBigMapRegionName = Area(anchor=ANCHOR_TOP_RIGHT)
AreaBigMapRegionSelect = Area(anchor=ANCHOR_TOP_RIGHT, expand=True)
IconBigMapRegionMenuClose = ImgIcon(
    print_log=LOG_NONE,
    threshold=0.78,
    gray_limit=(185, 255),
    anchor=ANCHOR_TOP_RIGHT,
    paddings=(15, 15, 20, 20),
)
IconBigMapHomeFeature = ImgIcon(threshold=0.90, hsv_limit=([10, 0, 190], [30, 80, 255]))
AreaBigMapTeleporterSelect = Area(anchor=ANCHOR_RIGHT_CENTER)
AreaBigMapMeteorText = Area(anchor=ANCHOR_TOP_LEFT)
# 大地图材料追踪
AreaBigMapMaterialTypeSelect = Area(anchor=ANCHOR_CENTER)
AreaBigMapMaterialSelect = Area(anchor=ANCHOR_CENTER)
AreaBigMapMaterialTrackConfirm = Area(anchor=ANCHOR_CENTER)

# 大世界采集、跳跃、移动、跳过等相关的UI
AreaDialog = Area(anchor=ANCHOR_CENTER)
AreaPickup = Area(anchor=ANCHOR_CENTER, expand=True)
TextPickUp = Text("拾取", cap_area = AreaPickup)
IconPickupFeature = ImgIcon(print_log=LOG_NONE, threshold=0.75, gray_limit=(210, 255))
IconSetdownFeature = ImgIcon(print_log=LOG_WHEN_TRUE, threshold=0.75, gray_limit=(210, 255))
IconTalkFeature = ImgIcon(print_log=LOG_WHEN_TRUE, threshold=0.75, gray_limit=(210, 255))
IconSkip = ImgIcon(print_log=LOG_NONE, threshold=0.73, gray_limit=(210, 255), anchor=ANCHOR_BOTTOM_RIGHT)
IconClickSkip = ImgIcon(print_log=LOG_WHEN_TRUE, threshold=0.80, gray_limit=(210, 255), anchor=ANCHOR_BOTTOM_RIGHT)
AreaDialogSelection = Area(anchor=ANCHOR_RIGHT_CENTER)
IconSkipDialog = ImgIcon(print_log=LOG_NONE, threshold=0.73, gray_limit=(210, 255), anchor=ANCHOR_BOTTOM_RIGHT)
IconMovementWalk = ImgIcon(print_log=LOG_NONE, threshold=0.85, hsv_limit=([0, 0, 210], [180, 50, 255]), anchor=ANCHOR_BOTTOM_RIGHT)
IconMovementSpotJump = ImgIcon(print_log=LOG_NONE, threshold=0.85, hsv_limit=([10, 0, 200], [20, 100, 255]), anchor=ANCHOR_BOTTOM_RIGHT)
AreaMaterialGetText = Area(anchor=ANCHOR_BOTTOM_LEFT)
AreaAbilityButton = Area(anchor=ANCHOR_BOTTOM_RIGHT)
AreaSubAbilityButton = Area(anchor=ANCHOR_BOTTOM_RIGHT)

# 钓鱼相关
IconFishingNoFish = ImgIcon(print_log=LOG_WHEN_TRUE, threshold=0.90, hsv_limit=([0,0,175], [20,255,255]), anchor=ANCHOR_TOP_CENTER) # 鱼掉光时候的图标
AreaFishingDetection = Area(anchor=ANCHOR_CENTER, expand=True)  # B区域（鱼进度检测区域）
AreaFishingIcons = Area(anchor=ANCHOR_BOTTOM_RIGHT)
IconFishingHomeFeature = ImgIcon(print_log=LOG_NONE, threshold=0.80, gray_limit=(210, 255))      # 取消钓陨星
IconFishingMiralandFeature = ImgIcon(print_log=LOG_NONE, threshold=0.80, gray_limit=(210, 255))  # 取消钓鱼
IconFishingFinish = ImgIcon(print_log=LOG_NONE, threshold=0.80, gray_limit=(210, 255))  # 收竿图标
IconFishingStrike = ImgIcon(print_log=LOG_NONE, threshold=0.80, gray_limit=(210, 255)) # 提竿图标
IconFishingPullLine = ImgIcon(print_log=LOG_NONE, threshold=0.80, gray_limit=(210, 255))  # 大世界拉扯鱼线图标
IconFishingPullLineHome = ImgIcon(print_log=LOG_NONE, threshold=0.80, gray_limit=(210, 255))  # 家园拉扯鱼线图标
IconFishingReelIn = ImgIcon(print_log=LOG_NONE, threshold=0.80, gray_limit=(210, 255))  # 收线图标

# 幻境挑战页面
ButtonHuanjingGo = Button(print_log=LOG_WHEN_TRUE, anchor=ANCHOR_CENTER)
AreaHuanjingMonsterEntrace = Area(anchor=ANCHOR_CENTER)
TextHuanjingMonsterEntrace = Text("魔物试炼幻境", cap_area = AreaHuanjingMonsterEntrace)
AreaHuanjingBlessEntrace = Area(anchor=ANCHOR_CENTER)
TextHuanjingBlessEntrace = Text("祝福闪光幻境", cap_area = AreaHuanjingBlessEntrace)
AreaHuanjingZiyangEntrace = Area(anchor=ANCHOR_CENTER)
TextHuanjingZiyangEntrace = Text("奇想滋养幻境", cap_area = AreaHuanjingZiyangEntrace)
AreaHuanjingJihuaEntrace = Area(anchor=ANCHOR_CENTER)
TextHuanjingJihuaEntrace = Text("素材激化幻境", cap_area = AreaHuanjingJihuaEntrace)
AreaHuanjingBossEntrace = Area(anchor=ANCHOR_CENTER)
TextHuanjingBossEntrace = Text("心之突破幻境", cap_area = AreaHuanjingBossEntrace)

# 祝福闪光幻境相关
AreaBlessHuanjingLevelsSelect = Area(anchor=ANCHOR_TOP_LEFT, expand=True)
AreaBlessHuanjingDifficulty3 = Area(anchor=ANCHOR_TOP_RIGHT)
TextBlessHuanjingDifficulty3 = Text("困难", cap_area=AreaBlessHuanjingDifficulty3)
ButtonBlessHuanjingQuickPlay = Button(print_log=LOG_WHEN_TRUE, anchor=ANCHOR_BOTTOM_RIGHT)
ButtonBlessHuanjingNumMax = Button(print_log=LOG_WHEN_TRUE, anchor=ANCHOR_CENTER)
ButtonHuanjingConfirm = Button(print_log=LOG_ALL, threshold=0.99, anchor=ANCHOR_CENTER)
ButtonHuanjingCancel = Button(print_log=LOG_ALL, threshold=0.99, anchor=ANCHOR_CENTER)
AreaBlessHuanjingFullWarning = Area(anchor=ANCHOR_CENTER)

# 素材激化幻境相关
ButtonJihuaInnerGo = Button(print_log=LOG_WHEN_TRUE, anchor=ANCHOR_BOTTOM_RIGHT)
AreaTextJihuatai = Area(anchor=ANCHOR_CENTER, expand=True)
TextJihuatai = Text("打开素材激化台", cap_area = AreaTextJihuatai)
AreaJihuaTargetSelect = Area(anchor=ANCHOR_TOP_RIGHT)
AreaJihuaCostSelect = Area(anchor=ANCHOR_TOP_LEFT, expand=True)
ButtonJihuaNumMax = Button(print_log=LOG_WHEN_TRUE, anchor=ANCHOR_CENTER)
ButtonJihuaNumConfirm = Button(print_log=LOG_WHEN_TRUE, anchor=ANCHOR_CENTER)
ButtonJihuaFinallyConfirm = Button(print_log=LOG_WHEN_TRUE, threshold=0.99, anchor=ANCHOR_BOTTOM_RIGHT)
# AreaJihuaNumOrQualityChooseButton = Area(anchor=ANCHOR_BOTTOM_LEFT)
# AreaJihuaNumOrQualityChooseList = Area(anchor=ANCHOR_BOTTOM_LEFT)
ButtonJihuaSort = Button(print_log=LOG_WHEN_TRUE, anchor=ANCHOR_BOTTOM_LEFT)
AreaJihuaFirstMaterial = Area(anchor=ANCHOR_TOP_LEFT)

# 魔物试炼幻境相关
# 基本可以复用祝福闪光幻境

# 每周幻境相关
AreaWeeklyCountText = Area(anchor=ANCHOR_CENTER)

# 美鸭梨挖掘相关
ButtonDigGather = Button(print_log=LOG_WHEN_TRUE, anchor=ANCHOR_RIGHT_CENTER)
ButtonDigGatherConfirm = Button(print_log=LOG_WHEN_TRUE, anchor=ANCHOR_CENTER)
ButtonDigAgain = Button(print_log=LOG_WHEN_TRUE, anchor=ANCHOR_CENTER)
AreaDigingNumText = Area(anchor=ANCHOR_RIGHT_CENTER)
AreaDigMainTypeSelect = Area()
AreaDigSubTypeSelect = Area()
AreaDigItemSelect = Area()
ButtonDigConfirm = Button(print_log=LOG_WHEN_TRUE)
ButtonDigTime20h = Button(print_log=LOG_WHEN_TRUE, threshold=0.95)

# 朝夕心愿相关
AreaZxxyEnergy = Area(anchor=ANCHOR_CENTER)
ButtonZxxyEntrance = Button(print_log=LOG_WHEN_TRUE, anchor=ANCHOR_CENTER)
IconZxxyFeature = ImgIcon(print_log=LOG_WHEN_TRUE, threshold=0.90, gray_limit=(180, 255), anchor=ANCHOR_BOTTOM_CENTER)
AreaZxxyScore = Area(anchor=ANCHOR_RIGHT_CENTER)
AreaZxxyRewards = Area(anchor=ANCHOR_RIGHT_CENTER)
AreaZxxyTaskText = Area(anchor=ANCHOR_BOTTOM_CENTER)
IconZxxyTaskFinished = ImgIcon(print_log=LOG_WHEN_TRUE, anchor=ANCHOR_BOTTOM_CENTER)

# 星海拾光相关
ButtonXhsgEntrance = Button(print_log=LOG_WHEN_TRUE, anchor=ANCHOR_CENTER)
IconXhsgFeature = ImgIcon(print_log=LOG_WHEN_TRUE, threshold=0.90, hsv_limit=([10, 40, 150], [35, 150, 255]), anchor=ANCHOR_BOTTOM_CENTER)
AreaXhsgScore = Area(anchor=ANCHOR_RIGHT_CENTER)
AreaXhsgRewards = Area(anchor=ANCHOR_RIGHT_CENTER)
AreaXhsgTaskText = Area(anchor=ANCHOR_BOTTOM_CENTER)
IconXhsgTaskFinished = ImgIcon(print_log=LOG_WHEN_TRUE, anchor=ANCHOR_BOTTOM_CENTER)
ButtonXhsgBooklookLike = Button(print_log=LOG_ALL, anchor=ANCHOR_BOTTOM_RIGHT)
IconXhsgGroupChatFeature = ImgIcon(print_log=LOG_WHEN_TRUE, anchor=ANCHOR_TOP_LEFT)
TextChangeMusic = Text("编辑歌单", cap_area = AreaPickup)
TextTransAnimal = Text("变身", cap_area = AreaPickup)
ButtonXhsgBottleClose = Button(print_log=LOG_WHEN_TRUE, anchor=ANCHOR_CENTER)
TextDeliveryBottle = Text("投递", cap_area = AreaPickup)
GameImgStarCrystal = GameImg(name="T_UI_map_img_icon_star_02")

# 换装界面
IconWardrobeFeature = ImgIcon(print_log=LOG_WHEN_TRUE, threshold=0.90, hsv_limit=([0, 0, 250], [30, 50, 255]), anchor=ANCHOR_LEFT_CENTER)

# 能力配置界面
IconAbilityFeature = ImgIcon(print_log=LOG_WHEN_TRUE, threshold=0.90, gray_limit=(245, 255), anchor=ANCHOR_TOP_RIGHT)
ButtonAbilityConfig = ImgIcon(print_log=LOG_ALL, threshold=0.99, anchor=ANCHOR_BOTTOM_RIGHT)
ButtonAbilityChangeList = Button(print_log=LOG_WHEN_TRUE, threshold=0.75, gray_limit=(250, 255), anchor=ANCHOR_TOP_RIGHT)
IconAbilityFloat = ImgIcon()    # 泡泡套跳跃
IconAbilityWing = ImgIcon()    # 飞鸟套跳跃
IconAbilityAnimal = ImgIcon()    # 清洁
IconAbilityInsect = ImgIcon()      # 捕虫
IconAbilityFish = ImgIcon()     # 钓鱼
IconAbilityRhythms = ImgIcon()  # 万物交响
IconAbilityFly = ImgIcon()      # 滑翔
IconAbilitySmall = ImgIcon()    # 变小
IconAbilityBig = ImgIcon()    # 变大
IconAbilityStick = ImgIcon()    # 黏黏爪
IconAbilityFlourish = ImgIcon()    # 芳间巡游
IconAbilityShapeshifting = ImgIcon()    # 化万相
IconAbilityStarCollect = ImgIcon() # 采星
IconAbilityMachine = ImgIcon() # 械控
IconAbilityMachineInfuse = ImgIcon() # 械控注入
IconAbilityMachineExtract = ImgIcon() # 械控抽取
IconAbilitySnow = ImgIcon() # 幸福雪未融
IconAbilityStone = ImgIcon() # 鉴石
IconAbilitySylvanGlow = ImgIcon() # 栖林沐光（引蝶）
IconAbilityWaterWalk = ImgIcon() # 水上漫步
IconAbilityWaterWalkQuit = ImgIcon() # 水上漫步（开启后）
IconAbilitySnowSub = ImgIcon(threshold=0.85, hsv_limit=([0, 0, 210], [30, 70, 255]), anchor=ANCHOR_BOTTOM_RIGHT)
IconAbilitySnowQuit = ImgIcon(threshold=0.85, hsv_limit=([0, 0, 210], [30, 70, 255]), anchor=ANCHOR_BOTTOM_RIGHT)
AreaAbilityChange = Area(anchor=ANCHOR_RIGHT_CENTER)
ButtonAbilitySave = Button(print_log=LOG_WHEN_TRUE, anchor=ANCHOR_BOTTOM_RIGHT)
AreaAbilityPlanChangeButton = Area(anchor=ANCHOR_TOP_LEFT)
AreaAbilityPlan1Button = Area(anchor=ANCHOR_TOP_LEFT)
AreaAbilityPlan2Button = Area(anchor=ANCHOR_TOP_LEFT)
AreaAbilityPlan3Button = Area(anchor=ANCHOR_TOP_LEFT)
AreaAbilityPlan4Button = Area(anchor=ANCHOR_TOP_LEFT)
AreaAbilityPlan5Button = Area(anchor=ANCHOR_TOP_LEFT)

# 素材相关
IconMaterialTypeAnimal = ImgIcon(print_log=LOG_WHEN_TRUE)
IconMaterialTypePlant = ImgIcon(print_log=LOG_WHEN_TRUE)
IconMaterialTypeInsect = ImgIcon(print_log=LOG_WHEN_TRUE)
IconMaterialTypeFish = ImgIcon(print_log=LOG_WHEN_TRUE)
IconMaterialTypeMonster = ImgIcon(print_log=LOG_WHEN_TRUE)
IconMaterialTypeOther = ImgIcon(print_log=LOG_WHEN_TRUE)
IconMaterialTypeDig1 = ImgIcon(print_log=LOG_WHEN_TRUE)

# 拍照相关
IconPhotoFeature = ImgIcon(print_log=LOG_WHEN_TRUE, threshold=0.90, hsv_limit=([0, 0, 195], [40, 95, 255]), anchor=ANCHOR_TOP_CENTER, paddings=(0,0,60,0))
IconPhotoPost = ImgIcon(print_log=LOG_ALL, threshold=0.90, gray_limit=(240, 255), anchor=ANCHOR_BOTTOM_RIGHT)
ButtonPhotoDelete = Button(print_log=LOG_WHEN_TRUE, anchor=ANCHOR_BOTTOM_LEFT)
ButtonPhotoDeleteConfirm = Button(print_log=LOG_WHEN_TRUE, anchor=ANCHOR_CENTER)

# 大月卡，奇迹之旅
AreaMonthlyStart = Area(anchor=ANCHOR_CENTER)
TextMonthlyStart = Text("开启探索", cap_area=AreaMonthlyStart)
ButtonMonthlyPassAward = Button(print_log=LOG_WHEN_TRUE, anchor=ANCHOR_CENTER)
AreaMonthlyPassTab1 = Area(anchor=ANCHOR_TOP_CENTER)
TextMonthlyPassTab1 = Text("旅行秘宝", cap_area=AreaMonthlyPassTab1)
AreaMonthlyPassTab2 = Area(anchor=ANCHOR_TOP_CENTER)
TextMonthlyPassTab2 = Text("旅行任务", cap_area=AreaMonthlyPassTab2)
AreaMonthlySwitch = Area(bounds=(0, 930, 320, 1040), anchor=ANCHOR_BOTTOM_LEFT)
TextMonthlyToParadise = Text("乐园构想", cap_area=AreaMonthlySwitch)
TextMonthlyToTravel = Text("奇迹之旅", cap_area=AreaMonthlySwitch)
AreaParadiseTaskTab = Area(bounds=(860, 0, 1080, 100), anchor=ANCHOR_TOP_CENTER)
TextParadiseTaskTab = Text("乐园纪事", cap_area=AreaParadiseTaskTab)
AreaParadiseAward = Area(bounds=(1400, 875, 1760, 1025), anchor=ANCHOR_BOTTOM_RIGHT)

# 奇迹之冠
AreaMiraCrownOverview = Area(anchor=ANCHOR_CENTER)
AreaMiraCrownEntrance = Area(anchor=ANCHOR_TOP_LEFT)
ButtonMiraCrownQuickReward = Button(anchor=ANCHOR_CENTER, print_log=LOG_ALL)
ButtonMiraCrownRank = Button(anchor=ANCHOR_TOP_CENTER, print_log=LOG_ALL, gray_limit=(50, 255))
AreaMiraCrownSecondDoor = Area(anchor=ANCHOR_CENTER)
AreaMiraCrownThirdDoor = Area(anchor=ANCHOR_CENTER)
ButtonMiraCrownStartChallenge = Button(anchor=ANCHOR_BOTTOM_RIGHT, print_log=LOG_ALL)
AreaMiraCrownAutoMatchButton = Area(anchor=ANCHOR_TOP_RIGHT)
ButtonMiraCrownNextStep = Button(anchor=ANCHOR_BOTTOM_LEFT, print_log=LOG_ALL)
ButtonMiraCrownConfirmMatch = Button(anchor=ANCHOR_BOTTOM_LEFT, print_log=LOG_ALL)
ButtonMiraCrownSkipAll = Button(anchor=ANCHOR_TOP_RIGHT, print_log=LOG_ALL, threshold=0.80, hsv_limit=([20,20,180], [30,100,255]))

# 奇迹之冠奖励
ButtonMiraCrownShop = Button(anchor=ANCHOR_BOTTOM_LEFT, print_log=LOG_ALL, threshold=0.90, hsv_limit=([0,0,190], [40,40,255]))
ButtonMiraCrownAward = Button(anchor=ANCHOR_BOTTOM_LEFT, print_log=LOG_ALL, threshold=0.90, hsv_limit=([0,0,190], [40,40,255]))
AreaMiraCrownShopItemList = Area(anchor=ANCHOR_TOP_CENTER)
ButtonMiraCrownShopMax = Button(anchor=ANCHOR_CENTER, print_log=LOG_ALL)
ButtonMiraCrownShopConfirm = Button(anchor=ANCHOR_CENTER, print_log=LOG_ALL)
ButtonMiraCrownRewardGet = Button(anchor=ANCHOR_CENTER, print_log=LOG_ALL)


# 活动相关
# 1.11大富翁活动
ButtonMonopolyEntrance = Button(print_log=LOG_WHEN_TRUE)
ButtonMonopolyConfirmDailyAward = Button(print_log=LOG_WHEN_TRUE)
ButtonMonopolySendBullet = Button(print_log=LOG_WHEN_TRUE, threshold=0.99)
ButtonMonopolyCloseBullet = Button(print_log=LOG_WHEN_TRUE)
AreaMonopolyDiceNum = Area()
IconMonopolyMapFeature = ImgIcon(print_log=LOG_WHEN_TRUE, threshold=0.99)
IconMonopolyMapFeature2 = ImgIcon(print_log=LOG_WHEN_TRUE, threshold=0.99)
IconMonopolyNikkiFeature = ImgIcon(print_log=LOG_WHEN_TRUE, threshold=0.99)
ButtonMonopolyRollDice = Button(print_log=LOG_WHEN_TRUE, threshold=0.99)
ButtonMonopolyStopFunBox = Button(print_log=LOG_WHEN_TRUE, threshold=0.99)
AreaMonopolyFunboxOptions = Area()
ButtonMonopolyStartQuestion = Button(print_log=LOG_WHEN_TRUE, threshold=0.99)
# IconMonopolyQuestionFeature = ImgIcon(print_log=LOG_WHEN_TRUE, threshold=0.99)
AreaMonopolyQuestion = Area()
AreaMonopolyAnswer = Area()
ButtonMonopolyLeaveGrid = Button(print_log=LOG_WHEN_TRUE, threshold=0.99)
ButtonMonopolyConfirmEvent = Button(print_log=LOG_WHEN_TRUE, threshold=0.99)
IconMonopolyTicketFeature = ImgIcon(print_log=LOG_WHEN_TRUE, threshold=0.99)
ButtonMonopolyTaskFull = Button(print_log=LOG_WHEN_TRUE, threshold=0.99)

# 小游戏相关
ButtonMinigameQuit = Button(print_log=LOG_ALL, threshold=0.99, anchor=ANCHOR_CENTER)
ButtonMinigameRetry = Button(print_log=LOG_ALL, threshold=0.99, anchor=ANCHOR_CENTER)
ButtonMinigameRetryOk = Button(print_log=LOG_ALL, threshold=0.99, anchor=ANCHOR_CENTER)
AreaMinigameEscSelect = Area(anchor=ANCHOR_BOTTOM_RIGHT)

# 使用物品相关
ButtonItemSetting = Button(print_log=LOG_WHEN_TRUE, anchor=ANCHOR_BOTTOM_CENTER, threshold=0.80, gray_limit=(210, 255))
ButtonItemFinishSetting = Button(print_log=LOG_ALL, anchor=ANCHOR_BOTTOM_RIGHT, threshold=0.97)
ButtonItemPlaceableItem = Button(print_log=LOG_WHEN_TRUE, anchor=ANCHOR_RIGHT_CENTER, threshold=0.80, gray_limit=(250, 255))
AreaItemFirstItem = Area(anchor=ANCHOR_TOP_RIGHT)
IconItemCantPlace = ImgIcon(print_log=LOG_WHEN_TRUE, threshold=0.99, hsv_limit=([0,0,210], [179,130,255]), anchor=ANCHOR_TOP_CENTER)
ButtonItemLanternConfirm = Button(print_log=LOG_WHEN_TRUE, anchor=ANCHOR_CENTER)

logger.info(f"ui_assets cost {round(time.time() - start_time, 2)}")
