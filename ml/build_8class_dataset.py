"""Build an auditable, domain-debiased 8-class Chinese emotion dataset for mental companionship."""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import random
import re
import shutil
import urllib.request

from ml.emotion_data import clean_weibo_text, is_low_info_text, load_jsonl, write_jsonl

ROOT = Path(__file__).resolve().parents[1]

LABELS_8 = ['angry', 'fear', 'happy', 'neutral', 'sad', 'surprise', 'anxious', 'exhausted']
LABEL_NAMES_8 = ['愤怒', '恐惧', '快乐', '中性', '悲伤', '惊奇', '焦虑', '疲惫']

PSYQA_BASE_URL = 'https://hf-mirror.com/datasets/lsy641/PsyQA/resolve/main'
PSYQA_FILES = ('valid.json', 'test.json', 'train.json')

CRISIS_RE = re.compile(r'自杀|轻生|割腕|跳楼|结束生命|不想活|自残|寻死|安乐死|遗书|吃安眠药|厌世|想不开')
HAPPY_GUARD_RE = re.compile(r'好开心|很开心|好激动|很激动|好高兴|很高兴|很期待|太幸福|真幸福')
NEGATION_TAIL_RE = re.compile(
    r'(?:不|没|没有|别|不要|不再|不会|从未|从不|并未|并不|不算|谈不上|丝毫不|不是)'
    r'(?:觉得|感到|感觉|会觉得|太|很|那么|怎么|算)?$'
)

ANXIOUS_STRONG_RE = re.compile(
    r'焦虑|焦躁|心慌|心神不宁|压力很大|压力好大|压力山大|压力太大|喘不过气|'
    r'提心吊胆|坐立不安|忐忑|惶恐|精神内耗|严重内耗|失眠|睡不着|'
    r'紧张得|很紧张|好紧张|紧张死了|发慌|焦头烂额|怕失败|怕考不好|胡思乱想'
)
EXHAUSTED_STRONG_RE = re.compile(
    r'心好累|心里累|心累|好累啊|好累呀|真的好累|觉得好累|感到好累|活得好累|活得太累|'
    r'太累了|我很累|很累|好累|太累|真累|累瘫|累惨|累垮|累死|'
    r'精疲力尽|精疲力竭|筋疲力尽|身心俱疲|身心疲惫|精神疲惫|心理疲惫|'
    r'心力交瘁|心力耗尽|精力耗尽|耗竭|耗尽|疲惫|疲倦|倦怠|职业倦怠|心理倦怠|'
    r'能量匮乏|心灵匮乏|撑不住|熬不住|没精力|没有精力|精力不足|没力气|没有力气|'
    r'提不起劲|提不起精神|打不起精神|没精神|毫无动力|没有动力|动力不足|缺乏动力|'
    r'行动力很低|行动力低|无力感|浑身无力|浑身乏力|没劲|没有劲|懒懒的|懈怠|'
    r'麻木了|被掏空|透支|不想动弹|每天都很累|虚脱|好疲|累觉不爱'
)

SAD_ANCHOR_RE = re.compile(r'难过|伤心|失落|痛苦|哭|委屈|孤独|寂寞|绝望|很沮丧|好沮丧')
ANGRY_ANCHOR_RE = re.compile(r'愤怒|生气|气死|忍无可忍|暴躁|火大|很恼火|好气啊|讨厌死')
FEAR_ANCHOR_RE = re.compile(r'好害怕|很害怕|恐惧|吓死|心理阴影|做噩梦|怕黑|惊恐|发抖|发怵')

QA_PREFIX_RE = re.compile(r'^(?:求助[:：]?\s*|请问一下[:：,，\s]*|请问[:：,，\s]*|[0-9]{1,2}岁[男女]?生?[，,、\s]+)')
QA_TAIL_RE = re.compile(
    r'(?:[，,。!！\s]*(?:我该|该|应该|不知道|请问|请问该|到底|究竟)?(?:怎么办|咋办|怎么破|如何解决|如何调节|如何缓解|怎么调节|怎么缓解|如何克服|如何改善|如何是好|该怎么做|怎么做才好|怎么应对|求解|求解答|求指点|正常吗|是不是有病)[?？!！。\s]*)$'
)
QA_SENTENCE_RE = re.compile(r'(?:怎么办|该怎么办|怎么做|如何调节|如何缓解|如何克服|请问|求解答|正常吗)[?？!！。]*$')

COMPANION_ANXIOUS_BANK = [
    '明天就要答辩了，紧张得手心一直冒汗，怎么都静不下来。',
    '一想到月底的考核指标，心里就慌得不行，喘不过气。',
    '这几天翻来覆去睡不着，脑子里全是没做完的事情。',
    '离截止日期只有两天了，越想赶进度越焦虑，完全集中不了注意力。',
    '最近压力大到失眠，稍微有点动静就会心慌。',
    '一直忍不住胡思乱想，总担心面试发挥不好会被刷下来。',
    '哪怕是休息时间心里也很忐忑，好像总有一根弦紧绷着。',
    '看着身边的同学一个个都拿到了结果，我焦躁得坐立不安。',
    '每次要上台汇报前都紧张到胃疼，脑子一片空白。',
    '害怕自己辜负家人的期待，这种沉重的压力压得人发慌。',
    '手机一响心就猛地一跳，生怕又是工作群里临时派活。',
    '总是在反复复盘白天说过的话，越想越内耗，根本停不下来。',
    '临近考试了，每天都在担心复习不完，心里七上八下的。',
    '明明没什么急事，但心神不宁了一整天，莫名其妙地恐慌。',
    '投出去的简历石沉大海，等待回复的每一天都特别煎熬焦灼。',
    '最近总觉得时间不够用，焦头烂额的，一团乱麻理不清。',
    '一想到明早还要开会汇报方案，现在就已经开始紧张了。',
    '对着电脑发呆两个小时，心里又急又慌，一个字也写不出来。',
    '担心实验数据一直出不来会影响毕业进度，最近天天失眠。',
    '害怕在人前出丑，每次轮到我发言时心跳都快得像打鼓。',
    '今天突然被通知下周提前检查，搞得我一下子慌了神。',
    '晚上躺在床上眼睛闭着，思绪却还在疯狂运转，焦虑得睡不着。',
    '一想到未来的规划就心慌意乱，不知道哪一步才算走对。',
    '各种事情堆在同一周赶工，感觉自己整个人都要绷不住了。',
    '怕做不好被批评，做每件小事都要反复确认十遍，好内耗。',
    '听到闹钟还没响就已经惊醒了，整晚都在焦虑工作的事。',
    '这学期选了太多课，期中周简直让我焦虑到怀疑人生。',
    '每次看到未读红点心里就发紧，总担心又出了什么纰漏。',
    '马上要体检了，等待结果前这段时间真是提心吊胆的。',
    '家里事和工作全挤到一块儿，急得嘴上都起泡了。',
    '很怕错过重要的通知，每隔两分钟就要看一眼手机，静不下来。',
    '一直在担心万一失败了怎么办，越想手心越凉。',
    '写论文卡在文献这一步好几天了，越卡越急躁焦虑。',
    '最近精神一直高度紧张，一点风吹草动就惊醒。',
    '刚换到新环境，每天都很忐忑怕适应不好，压力好大。',
    '担心跟不上团队节奏，晚上经常醒来反复看聊天记录。',
    '一想到马上要见重要客户，整个人都很局促不安。',
    '心里像压了块大石头，急切又茫然，喘口长气都觉得费劲。',
    '怕自己的努力最后白费，这种不确定感让我特别抓狂焦虑。',
    '明明方案改了很多遍，可还是心虚慌张，总怕哪里留了漏洞。',
    '今天被催了好几次进度，越被催心里越慌越容易出错。',
    '周末明明放假了，脑子里还是停不下来想下周的排期，好内耗。',
    '对未来特别迷茫又急切，晚上翻身到凌晨三点还没睡意。',
    '感觉周围人都在往前跑，只有我在原地焦虑打转。',
    '每次考试前都会莫名心悸手抖，明知道准备过还是慌。',
    '怕拒绝别人让人不开心，硬着头皮答应后自己又焦虑得要命。',
    '最近压力太大了，连吃饭都觉得胃里发紧没胃口。',
    '担心这个月的预算不够花，算账算得脑仁疼又发慌。',
    '明天的路演让我从上周就开始忐忑，今天更是睡不着了。',
    '心一直悬在半空中落不下来，很想赶紧有个确切答案。',
    '一边拖延不敢开始，一边又因为进度落后而严重焦虑。',
    '心里堵得慌又静不下心看书，翻一页就看一眼表。',
    '最近经常因为一点不确定性就坐立难安，急着想确认所有细节。',
    '一想到接下来连续半个月的排班表，血压都要升高了，好紧张。',
    '晚上做梦都在赶作业，醒来心跳得飞快，一整天都不安。',
    '家里老人生病住院，等医生消息的时候实在太提心吊胆了。',
    '担心自己表达不清引起误会，发一段几十个字的消息改了十分钟。',
    '最近注意力完全分散，满脑子都是没解决完的隐患，烦躁又心慌。',
    '距离截止还剩三小时，电脑突然卡死那一刻我急得头皮发麻。',
    '总是预设最坏的结果，把自己吓得整晚整晚地失眠。',
    '既想把事情做到完美，又怕能力不够掉链子，内心撕扯得好焦虑。',
    '刚收到复试通知，高兴了三秒紧接着就是铺天盖地的紧张和忐忑。',
    '每天醒来第一反应就是打开备忘录看今天有哪些 deadline，心慌得很。',
    '不敢关掉工作提醒，连洗澡都要把手机放旁边怕漏消息。',
    '最近神经绷得太紧，听到门响都会吓一跳然后心脏狂跳。',
    '害怕辜负了这次难得的机会，越在乎就越放不开手脚。',
    '一到周日晚上就开始对周一上班感到窒息和恐慌。',
    '最近心里乱糟糟的，急着想要一个出路却怎么也理不出头绪。',
    '马上要去一个完全陌生的城市生活，期待之余更多是惶恐不安。',
    '总怕被边缘化，连别人随口一句话都要在心里琢磨半天。',
    '备考进入最后十天，每天效率越来越低，心里慌得厉害。',
    '今天突然要跟领导单独谈话，等叫名字的那半小时坐立难安。',
    '心里一直有股无名急火在烧，怎么深呼吸都降不下心率。',
    '最近因为租房续约和换工作两件事同时压过来，焦虑到快失控了。',
    '明明已经核对过好几次材料了，临交之前还是怀疑自己填错了。',
    '总是担心明天会不会突然又有什么坏消息或者突发状况。',
    '看到别人进度飞快，我手忙脚乱地追赶，整个人都焦躁极了。',
    '这一阵子内耗特别严重，一点小事都能让我纠结大半夜。',
    '手头同时压了四个任务，每天都像在救火一样焦头烂额。',
    '一到深夜就开始反复怀疑自己的选择，越想越慌张。',
    '明天一早要面试，衣服挑好了还是紧张得在屋里来回踱步。',
    '感觉身体和精神都在透支，但停下来一分钟就更愧疚更焦虑。',
    '最近老是担心身体是不是出了问题，等待复查报告心里好慌。',
    '工作内容突然大改，原有的计划全被打乱了，急得像热锅上的蚂蚁。',
    '每次需要当场拍板做决定都心里没底，手心全是汗。',
    '朋友圈里大家看起来都那么顺利，看多了我真的焦虑到睡不着。',
    '越想快点入睡就越清醒，看表已经凌晨四点了，好焦躁。',
    '害怕这次汇报如果没通过，前面三个月的辛苦都要泡汤。',
    '近期连续遇到几个不确定变数，心情跟着悬上悬下，稳不住。',
    '刚接了一个超出舒适区的项目，每天上班前都要做很久心理建设。',
    '老想着万一被拒绝怎么收场，迟迟不敢迈出第一步，好内耗。',
    '这几周心里一直七上八下，一点都踏实不下来。',
    '今天手机信号不好错过了一个电话，害我焦虑了一整个下午。',
    '越靠近交稿时间心里越乱，生怕临门一脚掉链子。',
    '明明想好好休息，但一停下来脑袋里就自动播放待办清单。',
    '最近精神状态像拉满的弓，生怕哪天稍微碰一下就断了。',
    '对明天的新任务一点把握都没有，现在心慌得连水都喝不下。',
    '每天晚上都要把明天的日程在脑子里过三遍才敢合眼。',
    '总担心自己说错话得罪人，聚会回来后心里紧绷了半天。',
    '看着倒计时日历一天天减少，胸口闷得发慌。',
]

COMPANION_EXHAUSTED_BANK = [
    '最近真的好累啊，下班回到家连外套都不想脱，只想瘫在沙发上。',
    '连续加班两周了，感觉身体和心灵都被彻底掏空了。',
    '今天什么也没发生，就是莫名地提不起一点劲，好疲惫。',
    '白天强打精神应付完所有沟通，晚上关上门只觉得筋疲力尽。',
    '每天睁眼就是无止境的琐事，我好像已经有点麻木了。',
    '最近心里累得很，不是身体有多苦，是情绪耗竭得什么都不想管。',
    '撑了太久终于有点熬不住了，好想找个没人的地方昏睡三天。',
    '别人叫我出门吃饭我也懒得去，社交电量完全耗尽了。',
    '这阵子就像一直在透支精力，现在整个人彻底运转不动了。',
    '下了课回到宿舍只想躺平发呆，连刷手机都觉得费力。',
    '对着屏幕坐了一天，眼睛酸痛，大脑也沉重得转不动。',
    '最近行动力低到了极点，哪怕很小的一件事也拖着不想动弹。',
    '觉得自己好像一块挤干了水的海绵，一滴力气都榨不出来了。',
    '连续奔波了好几个城市，回到家浑身散架一样又困又累。',
    '长期绷着笑脸迎合大家，现在觉得心累到极致，只想独处静静。',
    '好像进入了一种很深的倦怠期，对平时喜欢的东西也没什么兴趣了。',
    '这段时间熬夜赶工太多，感觉整个人已经到了疲惫的临界点。',
    '其实不算难过，就是觉得好累好累，想把世界静音一会儿。',
    '每天机械地重复同样的流程，内心深处全是无力感和疲倦。',
    '今天走了两万步还要处理一大堆杂务，累得话都懒得说一句。',
    '睡眠根本补不回来这种疲惫，刚起床就想继续躺下。',
    '这周已经精疲力尽了，只求周末两天谁也别来打扰我。',
    '能量匮乏得很明显，看到长长的待办事项直接就想闭眼。',
    '照顾了太多人的情绪，轮到自己时才发现早就身心俱疲了。',
    '回到家甚至懒得开灯，坐在黑暗里放空了半个小时才动身去洗漱。',
    '反复沟通同一件事真的太消耗人了，我现在一点力气都不剩。',
    '感觉大脑像老化的机器一样发烫卡顿，实在撑不动了。',
    '好累呀，连解释自己为什么累的力气都没有。',
    '忙完这阵不仅没觉得轻松，反而有种被抽干灵魂的虚脱感。',
    '每天都很疲惫，仿佛背着一个看不见的沙袋在走路。',
    '周末原本计划了很多事，结果昏睡了一整天还是觉得没缓过来。',
    '心里灰扑扑的提不起精神，只想安静窝在被子里躲一躲。',
    '最近特别容易犯困和走神，明显是过度消耗后的后遗症。',
    '工作上总有做不完的返工，让人产生很强烈的职业倦怠。',
    '一想到明天还要早起挤地铁，现在就觉得浑身乏力。',
    '不是不想努力，是真的没精力了，连深呼吸都觉得累。',
    '刚开完三个小时的长会，现在脑子嗡嗡作响，累瘫了。',
    '连日来的琐碎消耗把我磨得毫无脾气，只剩下浓浓的倦意。',
    '情绪已经疲惫到连叹气都懒得叹，就想发呆看着天花板。',
    '哪怕睡够了八小时，醒来依然觉得身体沉重、疲惫不堪。',
    '这段时间扛了太多原本不该我扛的事，真的累垮了。',
    '朋友圈都不想点开，消息也不想回，电量彻底归零了。',
    '每天都在强行开机运行，其实后台早就耗尽内存了。',
    '刚才站起来拿水杯都差点晃一下，连续熬夜真是把身体透支坏了。',
    '心情谈不上多崩溃，就是很深很沉的疲惫感，动一下手指都嫌重。',
    '好想什么责任都暂时放下，哪怕只喘息半天也好。',
    '被无数个微小的烦心事反复磨损，现在整个人都很倦怠。',
    '回到房间把包往地上一扔就不想再动，太累太累了。',
    '今天应付了一整天复杂的人际关系，心累到极点。',
    '最近对什么都兴致缺缺，不是挑剔，是真的没有多余能量去感受了。',
    '身体明明还没生病，精神上却已经一副病怏怏提不起劲的样子。',
    '觉得自己快变成没有感情的打卡机器了，日复一日好疲倦。',
    '刚刚忙完期末周最后一场，走回宿舍路上脚步都是飘的，彻底累虚脱了。',
    '再这样连轴转下去真的要扛不住了，需要一场彻底的休息。',
    '面对大家的关心也只会说还好，其实内心已经疲惫到说不出第二句。',
    '不想吵也不想闹，只是彻底累了，需要停下来充充电。',
    '忙了整整一个月没喘过气，今晚只想关掉手机安静睡一觉。',
    '感觉身体被铅块坠着，早起那十分钟挣扎得像跑完马拉松。',
    '最近越来越容易疲倦，看书看两页眼皮就直打架。',
    '长期的精神紧绷卸下来后，反而迎来一阵铺天盖地的虚弱和疲劳。',
    '其实好多想法想推进，可精力跟不上了，心有余而力不足。',
    '今天一天说了太多违心又客套的话，回家觉得整张脸和心都好累。',
    '好想有人直接接管一天我的生活，让我安安心心躺着放空。',
    '拖着疲惫的步子走在夜路上，突然觉得自己撑了很久也很不容易。',
    '这几天头昏昏沉沉的，怎么休息都消不掉那股沉重的倦意。',
    '每次刚解决完一摊子事马上又来下一摊，累到连抱怨的力气都没了。',
    '精力见底的感觉真不好受，明明还想继续却只能原地熄火。',
    '这段时间仿佛一直在逆风骑车，蹬到小腿发酸却看不见终点。',
    '连吃最喜欢的夜宵都没味道了，纯粹是太疲惫想赶紧躺平。',
    '今天的能量条在下午三点就已经彻底变红，靠意志力熬到了现在。',
    '好想请个长假什么都不想，离开日常这些耗神的琐碎。',
    '情绪负荷过载之后，现在进入了低电量省电模式，懒得对任何事做反应。',
    '搬完家整理了一整天，浑身酸疼加上脑子放空，现在完全累瘫了。',
    '越是忙碌就越渴望彻底安静下来，我真的太需要休息了。',
    '看着窗外发呆半天没反应过来，精神状态已经明显耗竭。',
    '别人都觉得我很有活力，只有自己知道独处时有多精疲力尽。',
    '每天回家只想立刻卸妆洗澡钻进被窝，少说一句话是一句话。',
    '扛着高强度节奏跑了半年，终于到了不想再咬牙硬撑的时刻。',
    '这周连续四个早八加晚自习，觉得自己随时能在课桌上睡过去。',
    '身心都在喊停了，再不放慢节奏整个人要枯竭了。',
    '刚才把热茶放凉了都没喝一口，只是盯着桌面发怔，实在太累。',
    '每天都很困倦乏力，仿佛灵魂一直停在原地没有跟上脚步。',
    '最近最大的愿望不是升职加薪，而是能安安静静睡个不被叫醒的觉。',
    '觉得自己在感情和工作里都在单方面输出，早晚有一天会电量耗尽。',
    '好累，不图别人立刻懂我，只是此刻真的不想再强装坚强了。',
    '把最后一点任务交上去后，我盯着桌面足足呆坐了二十分钟，好疲惫。',
    '这一轮项目收尾把我熬成了干瘪的橘子，急需停下来休整一周。',
    '连点外卖选吃什么都要犹豫十分钟，决策疲劳加上身体疲惫太折磨人。',
    '白天强撑出来的从容到了夜里全碎成一声叹息，真累啊。',
    '好像无论怎么睡，眼皮底下和心里都一直挂着沉甸甸的疲倦。',
    '最近明显感觉心累胜过身累，很多事懒得计较也懒得解释了。',
    '今天实在撑不住提前下线休息了，身体已经发出警告。',
    '对热闹完全提不起兴致，此刻最奢侈的事就是独自安静地发呆。',
    '每天都在消耗存量能量，却找不到可以回血补给的出口。',
    '长途坐车加转车折腾了十个小时，现在只剩下一句好累。',
    '脑子像蒙了一层雾一样沉重，很多话到了嘴边都懒得往外说。',
    '这段时间不停地适应变化、解决问题，整个人都有点倦了。',
    '精力已经不够应付额外要求了，今天只想照顾好最基本的自己。',
    '看着满屋子还没收拾的行李叹了口气，浑身软绵绵地使不上劲。',
    '真的累到了骨子里，今晚只想好好睡一觉把所有念头都放空。',
]


def has_unnegated_match(text: str, pattern: re.Pattern[str]) -> bool:
    """Return True if at least one match of pattern is not immediately negated."""
    for match in pattern.finditer(text):
        prefix = text[max(0, match.start() - 6):match.start()]
        if not NEGATION_TAIL_RE.search(prefix):
            return True
    return False


def _trim_sentence_boundary(text: str, max_len: int = 160) -> str:
    if len(text) <= max_len:
        return text
    snippet = text[:max_len]
    for sep in ('。', '!', '！', ';', '；', ',', '，'):
        pos = snippet.rfind(sep)
        if pos >= 24:
            return snippet[:pos + 1].rstrip('，, ')
    return snippet.rstrip('，, ')


def _focus_slice(text: str, focus_re: re.Pattern[str], max_len: int = 160) -> str:
    if len(text) <= max_len:
        return text
    match = None
    for candidate in focus_re.finditer(text):
        prefix = text[max(0, candidate.start() - 6):candidate.start()]
        if not NEGATION_TAIL_RE.search(prefix):
            match = candidate
            break
    if match is None:
        return _trim_sentence_boundary(text, max_len=max_len)
    start = max(0, match.start() - max_len // 2)
    end = min(len(text), start + max_len)
    if end - start < max_len:
        start = max(0, end - max_len)
    if start > 0:
        for sep in ('。', '!', '！', '，', ',', ' '):
            pos = text.find(sep, start, min(match.start(), start + 35))
            if pos != -1:
                start = pos + 1
                break
    snippet = text[start:min(len(text), start + max_len)].strip(' ，,、:;：；')
    return _trim_sentence_boundary(snippet, max_len=max_len)


def extract_psyqa_statement(question: str, description: str, *, focus_re=None) -> str:
    """Convert PsyQA counseling post into declarative self-expression without Q&A framing shortcuts."""
    raw = (description or '').strip()
    if len(raw) < 12:
        raw = (question or '').strip()
    cleaned, _ = clean_weibo_text(raw, strip_emoji=True)
    if not cleaned:
        cleaned, _ = clean_weibo_text(question or '', strip_emoji=True)
    if not cleaned:
        return ''

    cleaned = QA_PREFIX_RE.sub('', cleaned).strip()
    sentences = [s.strip() for s in re.split(r'(?<=[。!！?？])\s*', cleaned) if s.strip()]
    filtered_sentences = [s for s in sentences if not QA_SENTENCE_RE.search(s)]
    sentences = filtered_sentences or sentences

    if focus_re is not None and sentences:
        hit_idx = next((i for i, s in enumerate(sentences) if has_unnegated_match(s, focus_re)), None)
        if hit_idx is not None:
            chosen = [sentences[hit_idx]]
            if len(chosen[0]) > 160:
                statement = _focus_slice(chosen[0], focus_re, max_len=160)
            else:
                if hit_idx > 0 and len(sentences[hit_idx - 1]) + len(chosen[0]) <= 155:
                    chosen.insert(0, sentences[hit_idx - 1])
                if hit_idx + 1 < len(sentences) and len(' '.join(chosen)) + len(sentences[hit_idx + 1]) <= 160:
                    chosen.append(sentences[hit_idx + 1])
                statement = ' '.join(chosen)
        else:
            q_cleaned, _ = clean_weibo_text(question or '', strip_emoji=True)
            q_cleaned = QA_PREFIX_RE.sub('', q_cleaned).strip()
            statement = q_cleaned if has_unnegated_match(q_cleaned, focus_re) else ' '.join(sentences[:2])
    else:
        statement = ' '.join(sentences[:2]) if sentences else cleaned

    for _ in range(3):
        updated = QA_TAIL_RE.sub('', statement).strip()
        if updated == statement:
            break
        statement = updated
    statement = statement.strip('?？ ，,、:;：；')
    statement = _trim_sentence_boundary(statement, max_len=160)
    if len(statement) < 10:
        return ''
    return statement


def _download_range_chunk(url: str, start: int, end: int) -> bytes:
    for attempt in range(4):
        try:
            req = urllib.request.Request(
                url,
                headers={'User-Agent': 'Mozilla/5.0', 'Range': f'bytes={start}-{end}'},
            )
            with urllib.request.urlopen(req, timeout=60) as resp:
                return resp.read()
        except Exception:
            if attempt == 3:
                raise


def _download_with_ranges(url: str, target: Path) -> None:
    from concurrent.futures import ThreadPoolExecutor

    head_req = urllib.request.Request(url, method='HEAD', headers={'User-Agent': 'Mozilla/5.0'})
    with urllib.request.urlopen(head_req, timeout=30) as head_resp:
        total_size = int(head_resp.headers.get('Content-Length') or 0)
        accept_ranges = str(head_resp.headers.get('Accept-Ranges') or '').lower()

    tmp = target.with_suffix('.tmp')
    if total_size <= 2 * 1024 * 1024 or 'bytes' not in accept_ranges:
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
        with urllib.request.urlopen(req, timeout=180) as resp, tmp.open('wb') as out_f:
            shutil.copyfileobj(resp, out_f, length=65536)
        tmp.replace(target)
        return

    chunk_size = 2 * 1024 * 1024
    ranges = [(s, min(total_size - 1, s + chunk_size - 1)) for s in range(0, total_size, chunk_size)]
    print(f'Downloading {target.name} ({total_size / (1024 * 1024):.1f} MB) in {len(ranges)} chunks...', flush=True)
    with ThreadPoolExecutor(max_workers=8) as executor, tmp.open('wb') as out_f:
        for idx, data in enumerate(executor.map(lambda r: _download_range_chunk(url, r[0], r[1]), ranges), 1):
            out_f.write(data)
            if idx % 10 == 0 or idx == len(ranges):
                print(f'  {target.name}: {idx}/{len(ranges)} chunks', flush=True)
    if tmp.stat().st_size != total_size:
        raise RuntimeError(f'Incomplete download for {target.name}: {tmp.stat().st_size} != {total_size}')
    tmp.replace(target)


def ensure_psyqa_cached(cache_dir: Path, files=PSYQA_FILES) -> list[Path]:
    """Download and cache PsyQA JSON splits from hf-mirror if not already cached locally."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for filename in files:
        target = cache_dir / filename
        if not target.is_file() or target.stat().st_size < 1024:
            url = f'{PSYQA_BASE_URL}/{filename}'
            _download_with_ranges(url, target)
            print(f'Cached {target} ({target.stat().st_size} bytes)', flush=True)
        paths.append(target)
    return paths


def _classify_psyqa_item(item: dict) -> tuple[str, str] | None:
    question = str(item.get('question') or '')
    description = str(item.get('description') or '')
    raw_combined = f'{question}\n{description}'
    if CRISIS_RE.search(raw_combined):
        return None

    kws = {k.strip() for k in str(item.get('keywords') or '').split(',') if k.strip()}
    raw_anx = has_unnegated_match(raw_combined, ANXIOUS_STRONG_RE)
    raw_exh = has_unnegated_match(raw_combined, EXHAUSTED_STRONG_RE)
    raw_sad = has_unnegated_match(raw_combined, SAD_ANCHOR_RE)
    raw_ang = has_unnegated_match(raw_combined, ANGRY_ANCHOR_RE)
    raw_fear = has_unnegated_match(raw_combined, FEAR_ANCHOR_RE)

    target = None
    focus_re = None
    if raw_exh and not raw_ang:
        target, focus_re = 'exhausted', EXHAUSTED_STRONG_RE
    elif (raw_anx or '焦虑情绪' in kws) and not raw_exh and not raw_ang:
        if raw_anx or ('焦虑情绪' in kws and bool(kws & {'恐慌无助', '工作学习', '情绪调节'})):
            target, focus_re = 'anxious', ANXIOUS_STRONG_RE
    elif '抑郁情绪' in kws and raw_sad and not raw_exh and not raw_anx and not raw_ang:
        target, focus_re = 'sad', SAD_ANCHOR_RE
    elif raw_ang and not raw_anx and not raw_exh and not raw_fear:
        target, focus_re = 'angry', ANGRY_ANCHOR_RE
    elif raw_fear and not raw_anx and not raw_exh and not raw_ang:
        target, focus_re = 'fear', FEAR_ANCHOR_RE
    if target is None:
        return None

    statement = extract_psyqa_statement(question, description, focus_re=focus_re)
    if not statement or CRISIS_RE.search(statement) or is_low_info_text(statement, min_chars=8):
        return None

    has_anx = has_unnegated_match(statement, ANXIOUS_STRONG_RE)
    has_exh = has_unnegated_match(statement, EXHAUSTED_STRONG_RE)
    has_sad = has_unnegated_match(statement, SAD_ANCHOR_RE)
    has_ang = has_unnegated_match(statement, ANGRY_ANCHOR_RE)
    has_fear = has_unnegated_match(statement, FEAR_ANCHOR_RE)

    if target == 'exhausted':
        if has_exh and not has_anx and not has_ang and not HAPPY_GUARD_RE.search(statement):
            return statement, 'exhausted'
    elif target == 'anxious':
        if not has_exh and not has_ang and (has_anx or '焦虑情绪' in kws):
            return statement, 'anxious'
    elif target == 'sad':
        if has_sad and not has_exh and not has_anx and not has_ang:
            return statement, 'sad'
    elif target == 'angry':
        if has_ang and not has_anx and not has_exh and not has_fear:
            return statement, 'angry'
    elif target == 'fear':
        if has_fear and not has_anx and not has_exh and not has_ang:
            return statement, 'fear'
    return None


def _stratified_split(rows: list[dict], seed: int = 42, val_ratio: float = 0.1, test_ratio: float = 0.1):
    rng = random.Random(seed)
    by_label = defaultdict(list)
    for row in rows:
        by_label[row['label']].append(row)
    train_rows, val_rows, test_rows = [], [], []
    for label, group in sorted(by_label.items()):
        rng.shuffle(group)
        n = len(group)
        n_test = max(1, round(n * test_ratio)) if n >= 10 else (1 if n >= 3 else 0)
        n_val = max(1, round(n * val_ratio)) if n >= 10 else (1 if n >= 2 else 0)
        if n_test + n_val >= n:
            n_test = max(0, n // 5)
            n_val = max(0, n // 5)
        test_rows.extend(group[:n_test])
        val_rows.extend(group[n_test:n_test + n_val])
        train_rows.extend(group[n_test + n_val:])
    return train_rows, val_rows, test_rows


def load_psyqa_subset(cache_dir: Path, seed: int = 42) -> tuple[list[dict], list[dict], list[dict], dict]:
    """Load, filter, cap, and split PsyQA items into 8-class conversational companion records."""
    paths = ensure_psyqa_cached(cache_dir)
    caps = {
        'anxious': 2800,
        'exhausted': 2400,
        'sad': 500,
        'angry': 350,
        'fear': 300,
    }
    seen_texts = set()
    buckets = defaultdict(list)
    skipped_crisis = 0

    for path in paths:
        items = json.loads(path.read_text(encoding='utf-8'))
        for item in items:
            raw_combined = f"{item.get('question', '')}\n{item.get('description', '')}"
            if CRISIS_RE.search(raw_combined):
                skipped_crisis += 1
                continue
            classified = _classify_psyqa_item(item)
            if not classified:
                continue
            statement, label = classified
            if statement in seen_texts or len(buckets[label]) >= caps[label]:
                continue
            seen_texts.add(statement)
            buckets[label].append({
                'text': statement,
                'text_no_emoji': statement,
                'label': label,
                'source': 'psyqa',
                'domain': 'psyqa',
                'has_emoji': False,
            })

    all_rows = [row for label in caps for row in buckets[label]]
    train_rows, val_rows, test_rows = _stratified_split(all_rows, seed=seed, val_ratio=0.1, test_ratio=0.1)
    stats = {
        'skipped_crisis': skipped_crisis,
        'total_selected': len(all_rows),
        'selected_by_label': {label: len(buckets[label]) for label in caps},
    }
    return train_rows, val_rows, test_rows, stats


def _deconflict_smp_split(rows: list[dict]) -> tuple[list[dict], dict]:
    kept = []
    reassigned = Counter()
    dropped = Counter()
    for row in rows:
        text = row['text']
        label = row['label']
        has_anx = has_unnegated_match(text, ANXIOUS_STRONG_RE)
        has_exh = has_unnegated_match(text, EXHAUSTED_STRONG_RE)
        if label in ('sad', 'fear') and has_anx and not has_exh:
            reassigned[f'{label}->anxious'] += 1
            kept.append(dict(row, label='anxious'))
        elif label == 'sad' and has_exh and not has_anx:
            reassigned['sad->exhausted'] += 1
            kept.append(dict(row, label='exhausted'))
        elif label in ('angry', 'neutral') and (has_anx or has_exh):
            dropped[label] += 1
        else:
            kept.append(dict(row))
    return kept, {'reassigned': dict(reassigned), 'dropped_collisions': dict(dropped)}


def _companion_rows(seed: int = 42) -> tuple[list[dict], list[dict], list[dict]]:
    all_rows = []
    for text in COMPANION_ANXIOUS_BANK:
        all_rows.append({
            'text': text,
            'text_no_emoji': text,
            'label': 'anxious',
            'source': 'companion',
            'domain': 'companion',
            'has_emoji': False,
        })
    for text in COMPANION_EXHAUSTED_BANK:
        all_rows.append({
            'text': text,
            'text_no_emoji': text,
            'label': 'exhausted',
            'source': 'companion',
            'domain': 'companion',
            'has_emoji': False,
        })
    return _stratified_split(all_rows, seed=seed, val_ratio=0.125, test_ratio=0.125)


def _deduplicate_split(rows: list[dict], excluded: set[str]) -> list[dict]:
    seen = set(excluded)
    result = []
    for row in rows:
        text = row['text']
        if not text or text in seen:
            continue
        seen.add(text)
        result.append(row)
    return result


def build_8class_dataset(
    cleaned_smp_dir: Path = ROOT / 'artifacts/cleaned_dataset',
    psyqa_cache_dir: Path = ROOT / 'artifacts/external_data/psyqa',
    output_dir: Path = ROOT / 'artifacts/dataset_8class',
    seed: int = 42,
) -> dict:
    """Build unified 8-class train/validation/test JSONL splits and audit report."""
    cleaned_smp_dir = Path(cleaned_smp_dir)
    output_dir = Path(output_dir)
    smp_train_raw = load_jsonl(cleaned_smp_dir / 'train.jsonl')
    smp_val_raw = load_jsonl(cleaned_smp_dir / 'validation.jsonl')
    smp_test_6 = load_jsonl(cleaned_smp_dir / 'official_test.jsonl')

    smp_train, smp_train_stats = _deconflict_smp_split(smp_train_raw)
    smp_val, smp_val_stats = _deconflict_smp_split(smp_val_raw)

    psy_train, psy_val, psy_test, psy_stats = load_psyqa_subset(psyqa_cache_dir, seed=seed)
    comp_train, comp_val, comp_test = _companion_rows(seed=seed)

    # Preserve official 8,000 SMP test rows intact while adding held-out PsyQA + companion test slices.
    test_8_combined = list(smp_test_6) + psy_test + comp_test
    test_texts = {r['text'] for r in test_8_combined}

    val_combined = _deduplicate_split(smp_val + psy_val + comp_val, excluded=test_texts)
    val_texts = {r['text'] for r in val_combined}

    train_combined = _deduplicate_split(smp_train + psy_train + comp_train, excluded=test_texts | val_texts)
    rng = random.Random(seed)
    rng.shuffle(train_combined)

    output_dir.mkdir(parents=True, exist_ok=True)
    write_jsonl(output_dir / 'train.jsonl', train_combined)
    write_jsonl(output_dir / 'validation.jsonl', val_combined)
    write_jsonl(output_dir / 'official_test.jsonl', test_8_combined)
    write_jsonl(output_dir / 'official_6class_test.jsonl', smp_test_6)

    def split_summary(rows):
        domain_labels = defaultdict(Counter)
        for item in rows:
            domain_labels[item.get('domain', 'unknown')][item['label']] += 1
        return {
            'count': len(rows),
            'label_distribution': dict(Counter(item['label'] for item in rows)),
            'domain_label_distribution': {k: dict(v) for k, v in sorted(domain_labels.items())},
        }

    samples_new_classes = {
        label: [r['text'] for r in train_combined if r['label'] == label][:5]
        for label in ('anxious', 'exhausted')
    }

    audit = {
        'labels': LABELS_8,
        'label_names': LABEL_NAMES_8,
        'seed': seed,
        'smp_deconflict': {
            'train': smp_train_stats,
            'validation': smp_val_stats,
        },
        'psyqa': psy_stats,
        'companion_bank': {
            'train': len(comp_train),
            'validation': len(comp_val),
            'test': len(comp_test),
        },
        'train': split_summary(train_combined),
        'validation': split_summary(val_combined),
        'official_test': split_summary(test_8_combined),
        'official_6class_test_count': len(smp_test_6),
        'sample_new_classes': samples_new_classes,
    }
    (output_dir / 'dataset_audit.json').write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding='utf-8')
    return audit


def main():
    parser = argparse.ArgumentParser(description='Build 8-class mental companion emotion dataset.')
    parser.add_argument('--cleaned-smp-dir', default='artifacts/cleaned_dataset')
    parser.add_argument('--psyqa-cache-dir', default='artifacts/external_data/psyqa')
    parser.add_argument('--output', default='artifacts/dataset_8class')
    parser.add_argument('--seed', type=int, default=42)
    args = parser.parse_args()

    def resolve(p):
        path = Path(p)
        return path if path.is_absolute() else ROOT / path

    audit = build_8class_dataset(
        cleaned_smp_dir=resolve(args.cleaned_smp_dir),
        psyqa_cache_dir=resolve(args.psyqa_cache_dir),
        output_dir=resolve(args.output),
        seed=args.seed,
    )
    compact = {
        split: {
            'count': audit[split]['count'],
            'label_distribution': audit[split]['label_distribution'],
        }
        for split in ('train', 'validation', 'official_test')
    }
    print(json.dumps(compact, ensure_ascii=False, indent=2), flush=True)


if __name__ == '__main__':
    main()
