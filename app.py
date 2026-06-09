from flask import Flask, render_template, request, redirect, url_for, session, flash, jsonify
from datetime import datetime, timedelta
from models import db, User, Train, Order, SysConfig
from utils import validate_id_card, refund_order, purchase_ticket, get_refund_rate
# 在现有 import 下方增加
from py12306 import get_tickets, load_stations, get_station_by_name
import time
""""""
""""""
app = Flask(__name__)
app.config['SECRET_KEY'] = 'mini12306_secret_key_2024'
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///mini12306.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
db.init_app(app)


def get_second_class_price(seats):
    """从 seats 对象列表中获取二等座价格，若找不到则取最低价"""
    if not seats:
        return 100.0

    for seat in seats:
        seat_type = getattr(seat, 'seat_type', '') or getattr(seat, 'name', '')
        if '二等座' in seat_type:
            price = getattr(seat, 'price', 100.0)
            return float(price)

    # 没有二等座：取所有席位最低价
    prices = [float(getattr(seat, 'price', 100.0)) for seat in seats]
    return min(prices) if prices else 100.0


def get_total_available_seats(seats):
    """计算该车次所有席位的余票总和"""
    if not seats:
        return 100  # 降级默认值

    total = 0
    for seat in seats:
        left = getattr(seat, 'left', 0)
        # 确保 left 是整数（可能为字符串，如 '9'）
        total += int(left) if str(left).isdigit() else 0

    return total if total > 0 else 50

def get_precise_station_names(city_name):
    """
    尝试获取指定城市内所有车站的精确名称。
    返回一个列表，包含该城市所有车站的官方标准名称。
    """
    try:
        # 获取该城市内所有车站的 Station 对象列表
        stations_in_city = get_stations_in_city(city_name)
        if not stations_in_city:
            # 如果没有找到，可能是输入的 city_name 本身就是精确站名，直接返回一个包含它自己的列表
            print(f"警告：未能找到城市 '{city_name}' 内的车站列表，直接将其作为站名尝试。")
            return [city_name]

        # 从 Station 对象中提取精确的站名
        precise_names = [station.name for station in stations_in_city]
        print(f"在城市 '{city_name}' 中找到以下车站: {', '.join(precise_names)}")
        return precise_names
    except Exception as e:
        print(f"获取城市 '{city_name}' 的站点列表时出错: {e}")
        # 发生异常时，返回一个包含原始输入的列表作为降级方案
        return [city_name]

def infer_province(station_name):
    """
    根据车站名称推断所属省级行政区（包括直辖市）。
    返回省份名称，如“北京”、“上海”、“广东”，若无法识别返回空字符串。
    """
    # 直辖市列表（直接匹配）
    direct_municipalities = {
        '北京': '北京', '上海': '上海', '天津': '天津', '重庆': '重庆','练塘':'上海'
    }

    # 城市→省份映射（普通省份）
    city_to_province = {
        # 广东
        '广州': '广东', '深圳': '广东', '珠海': '广东', '佛山': '广东', '惠州': '广东',
        '东莞': '广东', '中山': '广东', '江门': '广东', '肇庆': '广东', '汕头': '广东',
        '福田': '广东 深圳',
        # 江苏
        '南京': '江苏', '苏州': '江苏', '无锡': '江苏', '常州': '江苏', '徐州': '江苏',
        '南通': '江苏', '扬州': '江苏', '镇江': '江苏', '泰州': '江苏', '盐城': '江苏',
        # 浙江
        '杭州': '浙江', '宁波': '浙江', '温州': '浙江', '嘉兴': '浙江', '湖州': '浙江',
        '绍兴': '浙江', '金华': '浙江', '台州': '浙江',
        # 四川
        '成都': '四川', '绵阳': '四川', '宜宾': '四川', '德阳': '四川', '乐山': '四川',
        # 湖北
        '武汉': '湖北', '宜昌': '湖北', '襄阳': '湖北', '荆州': '湖北', '黄冈': '湖北',
        # 陕西
        '西安': '陕西', '咸阳': '陕西', '宝鸡': '陕西', '渭南': '陕西',
        # 河南
        '郑州': '河南', '洛阳': '河南', '开封': '河南', '新乡': '河南', '南阳': '河南',
        # 湖南
        '长沙': '湖南', '株洲': '湖南', '衡阳': '湖南', '岳阳': '湖南', '常德': '湖南',
        # 安徽
        '合肥': '安徽', '芜湖': '安徽', '蚌埠': '安徽', '安庆': '安徽', '黄山': '安徽',
        # 福建
        '福州': '福建', '厦门': '福建', '泉州': '福建', '漳州': '福建', '宁德': '福建',
        # 广西
        '南宁': '广西', '桂林': '广西', '柳州': '广西', '北海': '广西',
        # 云南
        '昆明': '云南', '丽江': '云南', '大理': '云南', '西双版纳': '云南',
        # 贵州
        '贵阳': '贵州', '遵义': '贵州', '六盘水': '贵州',
        # 甘肃
        '兰州': '甘肃', '天水': '甘肃', '酒泉': '甘肃',
        # 新疆
        '乌鲁木齐': '新疆', '克拉玛依': '新疆', '吐鲁番': '新疆',
        # 青海
        '西宁': '青海',
        # 宁夏
        '银川': '宁夏',
        # 内蒙古
        '呼和浩特': '内蒙古', '包头': '内蒙古', '鄂尔多斯': '内蒙古',
        # 黑龙江
        '哈尔滨': '黑龙江', '大庆': '黑龙江', '齐齐哈尔': '黑龙江',
        # 吉林
        '长春': '吉林', '吉林': '吉林', '延边': '吉林',
        # 辽宁
        '沈阳': '辽宁', '大连': '辽宁', '鞍山': '辽宁', '锦州': '辽宁',
        # 山东
        '济南': '山东', '青岛': '山东', '烟台': '山东', '威海': '山东', '潍坊': '山东',
        # 山西
        '太原': '山西', '大同': '山西', '长治': '山西',
        # 河北
        '石家庄': '河北', '唐山': '河北', '保定': '河北', '邯郸': '河北',
        # 江西
        '南昌': '江西', '九江': '江西', '赣州': '江西', '景德镇': '江西',
        # 香港、澳门、台湾
        '香港': '香港', '澳门': '澳门', '台北': '台湾', '高雄': '台湾', '台中': '台湾',
    }

    # 提取站名中的城市核心部分（例如“北京北” -> “北京”，“练塘” -> “上海”？不，练塘没有城市前缀）
    # 策略1：直接匹配站名中已知的城市名（最长匹配）
    city_found = None
    # 先匹配直辖市（最短匹配，因为“北京”比“北京北”短）
    for city in direct_municipalities:
        if station_name.startswith(city):
            city_found = city
            break
    if not city_found:
        # 再匹配普通城市（按名称长度降序，优先匹配长的）
        sorted_cities = sorted(city_to_province.keys(), key=len, reverse=True)
        for city in sorted_cities:
            if station_name.startswith(city):
                city_found = city
                break

    if city_found:
        # 直辖市直接返回
        if city_found in direct_municipalities:
            return direct_municipalities[city_found]
        else:
            return city_to_province.get(city_found, '')

    # 如果完全没匹配到，返回空（不添加省份前缀）
    return ''


def generate_fallback_trains():
    """为缺失的城市生成虚拟车次（以J开头）"""

    # 定义需要覆盖的目标城市列表（确保每个省份至少有一个代表城市）
    target_cities = [
        "北京", "上海", "广州", "深圳", "成都", "重庆", "武汉", "西安",
        "杭州", "南京", "长沙", "昆明", "贵阳", "南宁", "南昌", "福州",
        "合肥", "济南", "太原", "石家庄", "沈阳", "长春", "哈尔滨",
        "兰州", "西宁", "银川", "乌鲁木齐", "呼和浩特", "拉萨", "海口"
    ]
    # 核心枢纽站
    hub_station = "郑州"  # 使用精确站名，如“郑州”或“郑州东”，确保在数据库中可识别


    # 获取已经存在的车次中的到达站（去除省份前缀）
    existing_destinations = set()
    for train in Train.query.all():
        dest = train.end_station
        # 去除可能存在的省份前缀（如（广东）广州北 -> 广州北）
        if '）' in dest:
            dest = dest.split('）')[-1]
        existing_destinations.add(dest)

    count = 0
    for city in target_cities:
        # 检查该城市是否已作为终点存在（模糊匹配，如包含城市名）
        found = any(city in dest for dest in existing_destinations)
        if not found:
            # 生成虚拟车次
            train_no = f"J{count + 1:03d}"
            # 估算运行时间和票价（假设直线距离，实际可改进）
            # 这里简单根据城市名估算距离（仅示例，可实际使用地理库）
            # 为简化，统一设置4小时运行时间，票价200元
            start_time = datetime.now().replace(hour=8, minute=0, second=0, microsecond=0)
            arrival_time = start_time + timedelta(hours=4)
            price = 200.0
            total_seats = 200
            available_seats = 200

            train = Train(
                train_no=train_no,
                start_station=hub_station,
                end_station=city,  # 注意：可能没有省份前缀，但用户搜索时可以模糊匹配
                start_time=start_time,
                arrival_time=arrival_time,
                price=price,
                total_seats=total_seats,
                available_seats=available_seats
            )
            db.session.add(train)
            count += 1
    db.session.commit()
    print(f"生成了 {count} 条补充虚拟车次（J字头）")

# 手动指定某些城市优先使用的主站（可选，若留空则自动选择）
manual_main_station = {
    # 直辖市
    "北京": "北京",  # 北京站（普速+部分高铁），也可改用"北京西"或"北京南"
    "上海": "上海",  # 上海站（市中心），若想更多高铁可选"上海虹桥"
    "天津": "天津",  # 天津站
    "重庆": "重庆北",  # 重庆北站（高铁/普速综合）

    # 华北地区
    "石家庄": "石家庄",  # 石家庄站
    "太原": "太原",  # 太原站
    "呼和浩特": "呼和浩特",  # 呼和浩特站
    "沈阳": "沈阳",  # 沈阳站
    "大连": "大连",  # 大连站
    "长春": "长春",  # 长春站
    "哈尔滨": "哈尔滨",  # 哈尔滨站

    # 华东地区
    "南京": "南京",  # 南京站（市中心），若要多高铁可用"南京南"
    "苏州": "苏州",  # 苏州站
    "杭州": "杭州",  # 杭州站（城站），也可用"杭州东"
    "宁波": "宁波",  # 宁波站
    "合肥": "合肥",  # 合肥站
    "福州": "福州",  # 福州站
    "厦门": "厦门",  # 厦门站
    "南昌": "南昌",  # 南昌站
    "济南": "济南",  # 济南站
    "青岛": "青岛",  # 青岛站
    "徐州": "徐州",  # 徐州站（枢纽）

    # 华中地区
    "郑州": "郑州",  # 郑州站（普速+高铁），也可用"郑州东"
    "武汉": "武汉",  # 武汉站（高铁为主），也可用"武昌"（普速）
    "长沙": "长沙",  # 长沙站

    # 华南地区
    "广州": "广州",  # 广州站（市中心），也可用"广州南"
    "深圳": "深圳",  # 深圳站（罗湖）
    "南宁": "南宁",  # 南宁站
    "海口": "海口",  # 海口站

    # 西南地区
    "成都": "成都",  # 成都站（火车北站），也可用"成都东"
    "贵阳": "贵阳",  # 贵阳站
    "昆明": "昆明",  # 昆明站
    "拉萨": "拉萨",  # 拉萨站

    # 西北地区
    "西安": "西安",  # 西安站（市中心），也可用"西安北"
    "兰州": "兰州",  # 兰州站
    "西宁": "西宁",  # 西宁站
    "银川": "银川",  # 银川站
    "乌鲁木齐": "乌鲁木齐",  # 乌鲁木齐站

    # 东北（续）
    "齐齐哈尔": "齐齐哈尔",
    "牡丹江": "牡丹江",

    # 其他重要旅游城市
    "桂林": "桂林",  # 桂林站（市区）
    "张家界": "张家界",  # 张家界站
    "丽江": "丽江",  # 丽江站
    "大理": "大理",  # 大理站
    "三亚": "三亚",  # 三亚站

    # 港澳台（注意：py12306可能不支持，但留作映射）
    "香港": "香港西九龙",
    "澳门": "澳门",
    "台北": "台北",
}

def select_main_station(stations, city_name):
    """从车站列表中选择主要车站"""
    if not stations:
        return None
    # 1. 优先使用手动指定的站名
    if city_name in manual_main_station:
        target_name = manual_main_station[city_name]
        for s in stations:
            if s.name == target_name:
                return s
        print(f"警告：手动指定的站名 {target_name} 不在 {city_name} 的车站列表中")
    # 2. 其次，寻找名称完全等于城市名的站（如“北京”）
    for s in stations:
        if s.name == city_name:
            return s
    # 3. 再次，寻找名称以城市名开头，并包含“东”、“南”、“西”、“北”、“虹桥”等，选择最长的（一般是主站）
    candidates = []
    for s in stations:
        if s.name.startswith(city_name):
            # 如果站名后跟东/南/西/北/虹桥/机场等，认为是主要站
            if any(keyword in s.name for keyword in ["东", "南", "西", "北", "虹桥", "站"]):
                candidates.append(s)
    if candidates:
        # 返回名称最长的（例如“上海虹桥”比“上海西”更长）
        return max(candidates, key=lambda x: len(x.name))
    # 4. 降级：返回名称最短的（可能是老站）
    return min(stations, key=lambda x: len(x.name))

def init_real_trains_data():
    """
    从12306抓取多条线路的真实车次（自动处理城市→精确站名，避免重复train_no）
    """
    try:
        from py12306 import load_stations, get_stations_in_city, get_tickets
        from models import Order, Train
        from app import db  # 注意：如果这个函数在 app.py 内部，可以直接使用 db

        # 1. 加载全国站点数据（只需一次）
        load_stations()

        # 2. 定义你想抓取的核心城市（使用常用名称即可，函数会自动转换为精确站名）
        core_cities = [
            "北京", "上海", "广州", "深圳", "成都", "武汉", "西安",
            "杭州", "南京", "长沙", "重庆", "天津", "沈阳", "郑州"
        ]

        # 3. 为每个城市获取第一个主要车站（通常取该城市的第一个站）
        # 构建 city_station_map
        city_station_map = {}
        for city in core_cities:
            stations = get_stations_in_city(city)
            if not stations:
                print(f"错误：城市 {city} 没有找到任何车站，已跳过")
                continue
            main_station = select_main_station(stations, city)
            if main_station:
                city_station_map[city] = main_station
                print(f"城市「{city}」选择主要车站: {main_station.name}")
            else:
                print(f"无法为城市 {city} 选择主站")

        if not city_station_map:
            print("没有可用的城市，抓取失败")
            return False

        # 4. 清空旧车次（仅删除没有关联订单的车次，保留有订单的）
        trains_with_orders = [order.train_id for order in Order.query.all()]
        deleted = Train.query.filter(Train.id.notin_(trains_with_orders)).delete()
        print(f"已删除 {deleted} 条无订单关联的旧车次")

        # 5. 抓取日期（今天，你也可以改为明天或后天）
        date_str = datetime.now().strftime('%Y-%m-%d')

        total_count = 0
        skipped_duplicate = 0

        # 6. 遍历所有城市对（有序对，出发→到达）
        from itertools import permutations
        for src_city, dst_city in permutations(core_cities, 2):
            # 只抓取前 30 对避免太多（可根据需要调整或去掉限制）
            # 如果想抓所有对，删除下面两行
            if total_count > 1000:   # 限制总车次数量，防止过多
                break

            src_station = city_station_map.get(src_city)
            dst_station = city_station_map.get(dst_city)
            if not src_station or not dst_station:
                continue

            print(f"正在查询 {src_city}({src_station.name}) → {dst_city}({dst_station.name}) ...")

            try:
                tickets = get_tickets(
                    date=date_str,
                    src=src_station.code,
                    dst=dst_station.code
                )
            except Exception as e:
                print(f"查询 {src_city}→{dst_city} 失败: {e}")
                time.sleep(1)
                continue

            # 在 for t in tickets: 之前添加排序和切片
            sorted_tickets = sorted(tickets, key=lambda x: x.depart)  # 按出发时间排序
            for t in sorted_tickets[:20]:  # 只取前20个
                # 检查车次号是否已存在（避免重复）
                existing = Train.query.filter_by(train_no=t.train).first()
                if existing:
                    skipped_duplicate += 1
                    continue

                # 解析出发和到达时间（可能跨天）
                depart_time_str = t.depart   # 格式如 "08:00"
                arrive_time_str = t.arrive
                start_datetime = datetime.strptime(f"{date_str} {depart_time_str}", '%Y-%m-%d %H:%M')
                arrive_datetime = datetime.strptime(f"{date_str} {arrive_time_str}", '%Y-%m-%d %H:%M')
                # 如果到达时间早于出发时间，说明是第二天到达
                if arrive_datetime <= start_datetime:
                    arrive_datetime += timedelta(days=1)

                # 获取价格和余票
                price = get_second_class_price(t.seats)
                available = get_total_available_seats(t.seats)

                src_province = infer_province(src_station.name)
                dst_province = infer_province(dst_station.name)
                src_with_province = f"（{src_province}）{src_station.name}" if src_province else src_station.name
                dst_with_province = f"（{dst_province}）{dst_station.name}" if dst_province else dst_station.name

                # 创建 Train 对象
                train = Train(
                    train_no=t.train,
                    start_station=src_with_province,
                    end_station=dst_with_province,
                    start_time=start_datetime,
                    arrival_time=arrive_datetime,
                    price=price,
                    total_seats=available + 100,   # 模拟总座位数 = 余票 + 100（备用）
                    available_seats=available
                )
                db.session.add(train)
                total_count += 1

                # 每10条提交一次，避免事务过大
                if total_count % 10 == 0:
                    db.session.commit()

            # 城市对之间暂停1秒，避免请求过快
            time.sleep(1)

        # 最后提交剩余
        db.session.commit()
        print(f"抓取完成！新增车次: {total_count}，跳过重复车次: {skipped_duplicate}")
        # 生成补充车次（确保所有目标城市都有车次）
        generate_fallback_trains()
        return total_count > 0

    except Exception as e:
        db.session.rollback()
        print(f"全局抓取失败：{str(e)}")
        import traceback
        traceback.print_exc()
        # 生成补充车次（确保所有目标城市都有车次）
        generate_fallback_trains()
        return False

with app.app_context():
    db.create_all()
    # 创建管理员
    if not User.query.filter_by(username='admin').first():
        admin = User(username='admin', password='admin123', real_name='管理员',
                     id_card='11010119900307663X', phone='13800000000',
                     bank_card='6222000000000000000', balance=0, is_admin=True)
        db.session.add(admin)
    # 系统参数
    if not SysConfig.query.filter_by(key='refund_rate').first():
        db.session.add(SysConfig(key='refund_rate', value='0.05'))

        # 车次数据：优先尝试从12306抓取真实数据，失败则使用模拟数据
        if Train.query.count() == 0:
            if not init_real_trains_data():
                # 降级方案：原来的示例数据
                now = datetime.now()
                base_date = now.replace(hour=8, minute=0, second=0, microsecond=0)
                trains_data = [
                    ('G101', '北京', '上海', base_date, base_date + timedelta(hours=5), 553, 500),
                    ('G102', '上海', '北京', base_date + timedelta(hours=10), base_date + timedelta(hours=15), 553,
                     500),
                    ('K521', '广州', '成都', base_date + timedelta(days=1, hours=9),
                     base_date + timedelta(days=1, hours=21), 238, 300),
                    ('T202', '武汉', '西安', base_date + timedelta(hours=14), base_date + timedelta(hours=19), 180, 200)
                ]
                for tn, start, end, st, ar, price, seats in trains_data:
                    train = Train(train_no=tn, start_station=start, end_station=end,
                                  start_time=st, arrival_time=ar, price=price,
                                  total_seats=seats, available_seats=seats)
                    db.session.add(train)
                db.session.commit()

        db.session.commit()

@app.route('/')
def index():
    return redirect(url_for('login'))

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        user = User.query.filter_by(username=username, password=password).first()
        if user:
            session['user_id'] = user.id
            session['is_admin'] = user.is_admin
            flash('登录成功', 'success')
            if user.is_admin:
                return redirect(url_for('admin_dashboard'))
            return redirect(url_for('search_trains'))
        flash('用户名或密码错误', 'danger')
    return render_template('login.html')

@app.route('/logout')
def logout():
    session.clear()
    flash('已退出登录', 'info')
    return redirect(url_for('login'))

@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        data = request.form
        if not validate_id_card(data['id_card']):
            flash('身份证号码不合法', 'danger')
            return render_template('register.html')
        if User.query.filter_by(phone=data['phone']).first():
            flash('手机号已注册', 'danger')
            return render_template('register.html')
        if User.query.filter_by(username=data['username']).first():
            flash('用户名已存在', 'danger')
            return render_template('register.html')
        user = User(
            username=data['username'],
            password=data['password'],
            real_name=data['real_name'],
            id_card=data['id_card'],
            phone=data['phone'],
            bank_card=data['bank_card'],
            balance=5000.0
        )
        db.session.add(user)
        db.session.commit()
        flash('注册成功，请登录', 'success')
        return redirect(url_for('login'))
    return render_template('register.html')

@app.route('/trains')
def search_trains():
    if 'user_id' not in session or session.get('is_admin'):
        return redirect(url_for('login'))
    start = request.args.get('start', '')
    end = request.args.get('end', '')
    date_str = request.args.get('date', '')
    trains = []
    if start and end and date_str:
        try:
            target_date = datetime.strptime(date_str, '%Y-%m-%d').date()
        except:
            target_date = datetime.now().date()
        query = Train.query.filter(
            Train.start_station.like(f'%{start}%'),
            Train.end_station.like(f'%{end}%'),
            db.func.date(Train.start_time) == target_date
        )
        trains = query.all()
    return render_template('index.html', trains=trains, start=start, end=end, date=date_str)

@app.route('/purchase/<int:train_id>', methods=['GET', 'POST'])
def purchase(train_id):
    if 'user_id' not in session or session.get('is_admin'):
        return redirect(url_for('login'))
    train = Train.query.get_or_404(train_id)
    user = User.query.get(session['user_id'])
    if request.method == 'POST':
        order_id, msg = purchase_ticket(user.id, train.id)
        if order_id:
            flash(f'购票成功！订单号：{order_id}', 'success')
            return redirect(url_for('my_orders'))
        else:
            flash(f'购票失败：{msg}', 'danger')
    return render_template('purchase.html', train=train, user_balance=user.balance)

@app.route('/orders')
def my_orders():
    if 'user_id' not in session or session.get('is_admin'):
        return redirect(url_for('login'))
    user_id = session['user_id']
    # 查询所有订单，按订单日期倒序
    orders = db.session.query(Order, Train).join(Train, Order.train_id == Train.id).filter(Order.user_id == user_id).order_by(Order.order_date.desc()).all()
    return render_template('my_orders.html', orders=orders)

@app.route('/refund/<int:order_id>')
def refund(order_id):
    if 'user_id' not in session:
        return redirect(url_for('login'))
    order = Order.query.get(order_id)
    if not order or order.user_id != session['user_id'] or order.status != 'paid':
        flash('订单状态异常，无法退票', 'danger')
        return redirect(url_for('my_orders'))
    refund_amount, msg = refund_order(order_id)
    if msg == 'success':
        flash(f'退票成功，退款{refund_amount:.2f}元已退至账户余额', 'success')
    else:
        flash(f'退票失败：{msg}', 'danger')
    return redirect(url_for('my_orders'))

@app.route('/change_ticket/<int:order_id>', methods=['GET', 'POST'])
def change_ticket(order_id):
    if 'user_id' not in session:
        return redirect(url_for('login'))
    order = Order.query.get_or_404(order_id)
    if order.user_id != session['user_id'] or order.status != 'paid':
        flash('订单不可改签', 'danger')
        return redirect(url_for('my_orders'))
    if request.method == 'POST':
        new_train_id = request.form.get('new_train_id')
        if not new_train_id:
            flash('请选择新车次', 'danger')
            return redirect(url_for('change_ticket', order_id=order_id))
        try:
            refund_amount, refund_msg = refund_order(order_id)
            if refund_msg != 'success':
                raise Exception(f'原票退票失败：{refund_msg}')
            new_order_id, purchase_msg = purchase_ticket(session['user_id'], int(new_train_id))
            if not new_order_id:
                raise Exception(f'新车次购票失败：{purchase_msg}')
            flash(f'改签成功！原票已退{refund_amount:.2f}元，新订单已生成', 'success')
            return redirect(url_for('my_orders'))
        except Exception as e:
            db.session.rollback()
            flash(f'改签失败：{str(e)}', 'danger')
            return redirect(url_for('change_ticket', order_id=order_id))
    else:
        current_train = Train.query.get(order.train_id)
        candidate_trains = Train.query.filter(Train.id != order.train_id, Train.available_seats > 0).limit(10).all()
        return render_template('change_ticket.html', order=order, current_train=current_train, trains=candidate_trains)

@app.route('/admin/dashboard')
def admin_dashboard():
    if not session.get('is_admin'):
        return redirect(url_for('login'))
    trains = Train.query.all()
    return render_template('admin_dashboard.html', trains=trains)

@app.route('/admin/train/add', methods=['POST'])
def add_train():
    if not session.get('is_admin'):
        flash('无权限', 'danger')
        return redirect(url_for('login'))
    data = request.form
    try:
        start_time = datetime.strptime(data['start_time'], '%Y-%m-%dT%H:%M')
        arrival_time = datetime.strptime(data['arrival_time'], '%Y-%m-%dT%H:%M')
        train = Train(
            train_no=data['train_no'],
            start_station=data['start_station'],
            end_station=data['end_station'],
            start_time=start_time,
            arrival_time=arrival_time,
            price=float(data['price']),
            total_seats=int(data['total_seats']),
            available_seats=int(data['total_seats'])
        )
        db.session.add(train)
        db.session.commit()
        flash('车次添加成功', 'success')
    except Exception as e:
        flash(f'添加失败：{e}', 'danger')
    return redirect(url_for('admin_dashboard'))

@app.route('/admin/train/delete/<int:train_id>')
def delete_train(train_id):
    if not session.get('is_admin'):
        flash('无权限', 'danger')
        return redirect(url_for('login'))
    train = Train.query.get_or_404(train_id)
    # 检查是否存在未取消的订单
    active_order = Order.query.filter_by(train_id=train_id).filter(Order.status != 'cancelled').first()
    if active_order:
        flash('该车次尚有未取消的订单，无法删除', 'danger')
    else:
        db.session.delete(train)
        db.session.commit()
        flash('车次已删除', 'success')
    return redirect(url_for('admin_dashboard'))

@app.route('/admin/settings', methods=['GET', 'POST'])
def admin_settings():
    if not session.get('is_admin'):
        return redirect(url_for('login'))
    if request.method == 'POST':
        refund_rate = request.form.get('refund_rate')
        config = SysConfig.query.filter_by(key='refund_rate').first()
        if config:
            config.value = refund_rate
        else:
            config = SysConfig(key='refund_rate', value=refund_rate)
            db.session.add(config)
        db.session.commit()
        flash('系统参数已更新', 'success')
    rate = get_refund_rate()
    return render_template('admin_settings.html', refund_rate=rate)


@app.route('/admin/refresh_trains')
def admin_refresh_trains():
    if not session.get('is_admin'):
        flash('无权限', 'danger')
        return redirect(url_for('login'))

    if init_real_trains_data():
        flash('车次数据已从12306实时更新', 'success')
    else:
        flash('更新失败，请检查网络或稍后重试', 'danger')
    return redirect(url_for('admin_dashboard'))


@app.route('/transfer')
def transfer_search():
    if 'user_id' not in session or session.get('is_admin'):
        return redirect(url_for('login'))

    start = request.args.get('start', '')
    end = request.args.get('end', '')
    date_str = request.args.get('date', '')
    if not (start and end and date_str):
        return render_template('transfer.html', transfers=None, start=start, end=end, date=date_str)

    try:
        target_date = datetime.strptime(date_str, '%Y-%m-%d').date()
    except:
        target_date = datetime.now().date()

    # 1. 查询所有从起点出发的车次（模糊匹配）
    from_trains = Train.query.filter(
        Train.start_station.like(f'%{start}%'),
        Train.available_seats > 0,
        db.func.date(Train.start_time) == target_date
    ).all()

    # 2. 查询所有到达终点的车次
    to_trains = Train.query.filter(
        Train.end_station.like(f'%{end}%'),
        Train.available_seats > 0,
        db.func.date(Train.start_time) == target_date
    ).all()

    # 构建终点车次索引：按出发站分组
    to_trains_by_start = {}
    for t in to_trains:
        key = t.start_station
        if key not in to_trains_by_start:
            to_trains_by_start[key] = []
        to_trains_by_start[key].append(t)

    transfers = []
    for train1 in from_trains:
        mid_station = train1.end_station
        if mid_station in to_trains_by_start:
            for train2 in to_trains_by_start[mid_station]:
                # 计算换乘时间（train2出发时间 - train1到达时间）
                time_diff = (train2.start_time - train1.arrival_time).total_seconds() / 60
                if 30 <= time_diff <= 360:  # 30分钟到6小时
                    transfers.append({
                        'first': train1,
                        'second': train2,
                        'wait_minutes': int(time_diff)
                    })

    # 按等待时间排序，取前10个
    transfers.sort(key=lambda x: x['wait_minutes'])
    transfers = transfers[:10]

    return render_template('transfer.html', transfers=transfers, start=start, end=end, date=date_str)

@app.route('/account', methods=['GET', 'POST'])
def account():
    if 'user_id' not in session or session.get('is_admin'):
        return redirect(url_for('login'))
    user = User.query.get(session['user_id'])
    if request.method == 'POST':
        amount = float(request.form['amount'])
        if amount <= 0:
            flash('充值金额必须大于0', 'danger')
        else:
            user.balance += amount
            db.session.commit()
            flash(f'成功充值 ¥{amount:.2f}', 'success')
        return redirect(url_for('account'))
    return render_template('account.html', user=user)

if __name__ == '__main__':
    app.run(debug=True)