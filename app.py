from flask import Flask, render_template, request, redirect, url_for, session, flash, jsonify
from datetime import datetime, timedelta, date
from models import db, User, Train, Order, SysConfig, DailyTrain
from utils import validate_id_card, refund_order, purchase_ticket, get_refund_rate, ensure_daily_train, get_seat_price
from py12306 import get_tickets, load_stations, get_station_by_name, get_stations_in_city
import time

app = Flask(__name__)
app.config['SECRET_KEY'] = 'mini12306_secret_key_2024'
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///mini12306.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
db.init_app(app)

# ------------------- 辅助函数（站名处理、抓取真实车次等） -------------------
def get_second_class_price(seats):
    if not seats:
        return 100.0
    for seat in seats:
        seat_type = getattr(seat, 'seat_type', '') or getattr(seat, 'name', '')
        if '二等座' in seat_type:
            price_second = getattr(seat, 'price', 100.0)
            return float(price_second)
    prices = [float(getattr(seat, 'price', 100.0)) for seat in seats]
    return min(prices) if prices else 100.0

def get_total_available_seats(seats):
    if not seats:
        return 100
    total = 0
    for seat in seats:
        left = getattr(seat, 'left', 0)
        total += int(left) if str(left).isdigit() else 0
    return total if total > 0 else 50

def infer_province(station_name):
    direct_municipalities = {'北京': '北京', '上海': '上海', '天津': '天津', '重庆': '重庆', '练塘': '上海'}
    city_to_province = {
        '广州': '广东', '深圳': '广东', '珠海': '广东', '佛山': '广东', '惠州': '广东',
        '东莞': '广东', '中山': '广东', '江门': '广东', '肇庆': '广东', '汕头': '广东',
        '福田': '广东 深圳', '南京': '江苏', '苏州': '江苏', '无锡': '江苏', '常州': '江苏',
        '徐州': '江苏', '南通': '江苏', '扬州': '江苏', '镇江': '江苏', '泰州': '江苏',
        '盐城': '江苏', '杭州': '浙江', '宁波': '浙江', '温州': '浙江', '嘉兴': '浙江',
        '湖州': '浙江', '绍兴': '浙江', '金华': '浙江', '台州': '浙江', '成都': '四川',
        '绵阳': '四川', '宜宾': '四川', '德阳': '四川', '乐山': '四川', '武汉': '湖北',
        '宜昌': '湖北', '襄阳': '湖北', '荆州': '湖北', '黄冈': '湖北', '西安': '陕西',
        '咸阳': '陕西', '宝鸡': '陕西', '渭南': '陕西', '郑州': '河南', '洛阳': '河南',
        '开封': '河南', '新乡': '河南', '南阳': '河南', '长沙': '湖南', '株洲': '湖南',
        '衡阳': '湖南', '岳阳': '湖南', '常德': '湖南', '合肥': '安徽', '芜湖': '安徽',
        '蚌埠': '安徽', '安庆': '安徽', '黄山': '安徽', '福州': '福建', '厦门': '福建',
        '泉州': '福建', '漳州': '福建', '宁德': '福建', '南宁': '广西', '桂林': '广西',
        '柳州': '广西', '北海': '广西', '昆明': '云南', '丽江': '云南', '大理': '云南',
        '西双版纳': '云南', '贵阳': '贵州', '遵义': '贵州', '六盘水': '贵州', '兰州': '甘肃',
        '天水': '甘肃', '酒泉': '甘肃', '乌鲁木齐': '新疆', '克拉玛依': '新疆', '吐鲁番': '新疆',
        '西宁': '青海', '银川': '宁夏', '呼和浩特': '内蒙古', '包头': '内蒙古', '鄂尔多斯': '内蒙古',
        '哈尔滨': '黑龙江', '大庆': '黑龙江', '齐齐哈尔': '黑龙江', '长春': '吉林', '吉林': '吉林',
        '延边': '吉林', '沈阳': '辽宁', '大连': '辽宁', '鞍山': '辽宁', '锦州': '辽宁',
        '济南': '山东', '青岛': '山东', '烟台': '山东', '威海': '山东', '潍坊': '山东',
        '太原': '山西', '大同': '山西', '长治': '山西', '石家庄': '河北', '唐山': '河北',
        '保定': '河北', '邯郸': '河北', '南昌': '江西', '九江': '江西', '赣州': '江西',
        '景德镇': '江西', '香港': '香港', '澳门': '澳门', '台北': '台湾', '高雄': '台湾', '台中': '台湾'
    }
    for city in direct_municipalities:
        if station_name.startswith(city):
            return direct_municipalities[city]
    sorted_cities = sorted(city_to_province.keys(), key=len, reverse=True)
    for city in sorted_cities:
        if station_name.startswith(city):
            return city_to_province[city]
    return ''

def generate_fallback_trains():
    target_cities = [
        "北京", "上海", "广州", "深圳", "成都", "重庆", "武汉", "西安",
        "杭州", "南京", "长沙", "昆明", "贵阳", "南宁", "南昌", "福州",
        "合肥", "济南", "太原", "石家庄", "沈阳", "长春", "哈尔滨",
        "兰州", "西宁", "银川", "乌鲁木齐", "呼和浩特", "拉萨", "海口"
    ]
    existing_destinations = set()
    for train in Train.query.all():
        dest = train.end_station
        if '）' in dest:
            dest = dest.split('）')[-1]
        existing_destinations.add(dest)
    missing = [city for city in target_cities if city not in existing_destinations]
    hub_city = "郑州"
    hub_province = infer_province(hub_city)
    hub_station_display = f"（{hub_province}）{hub_city}" if hub_province else hub_city
    for i, city in enumerate(missing):
        province = infer_province(city)
        city_display = f"（{province}）{city}" if province else city
        train_no = f"J{i+1:03d}"
        start_time = datetime.now().replace(hour=8, minute=0, second=0, microsecond=0)
        arrival_time = start_time + timedelta(hours=4)
        price = 200.0
        total_seats = 200
        train = Train(
            train_no=train_no,
            start_station=hub_station_display,
            end_station=city_display,
            start_time=start_time,
            arrival_time=arrival_time,
            # 不再使用 price=price
            price_second=price,
            price_first=price * 1.5,
            price_premium=price * 2.0,
            total_seats=total_seats,
            available_seats=total_seats,
            total_second=int(total_seats * 0.7),
            total_first=int(total_seats * 0.2),
            total_premium=int(total_seats * 0.1)
        )
        db.session.add(train)
    db.session.commit()

manual_main_station = {
    "北京": "北京", "上海": "上海", "天津": "天津", "重庆": "重庆北",
    "石家庄": "石家庄", "太原": "太原", "呼和浩特": "呼和浩特", "沈阳": "沈阳",
    "大连": "大连", "长春": "长春", "哈尔滨": "哈尔滨", "南京": "南京",
    "苏州": "苏州", "杭州": "杭州", "宁波": "宁波", "合肥": "合肥",
    "福州": "福州", "厦门": "厦门", "南昌": "南昌", "济南": "济南",
    "青岛": "青岛", "徐州": "徐州", "郑州": "郑州", "武汉": "武汉",
    "长沙": "长沙", "广州": "广州", "深圳": "深圳", "南宁": "南宁",
    "海口": "海口", "成都": "成都", "贵阳": "贵阳", "昆明": "昆明",
    "拉萨": "拉萨", "西安": "西安", "兰州": "兰州", "西宁": "西宁",
    "银川": "银川", "乌鲁木齐": "乌鲁木齐", "齐齐哈尔": "齐齐哈尔",
    "牡丹江": "牡丹江", "桂林": "桂林", "张家界": "张家界", "丽江": "丽江",
    "大理": "大理", "三亚": "三亚", "香港": "香港西九龙", "澳门": "澳门", "台北": "台北"
}

def select_main_station(stations, city_name):
    if not stations:
        return None
    if city_name in manual_main_station:
        target_name = manual_main_station[city_name]
        for s in stations:
            if s.name == target_name:
                return s
    for s in stations:
        if s.name == city_name:
            return s
    candidates = []
    for s in stations:
        if s.name.startswith(city_name):
            if any(keyword in s.name for keyword in ["东", "南", "西", "北", "虹桥", "站"]):
                candidates.append(s)
    if candidates:
        return max(candidates, key=lambda x: len(x.name))
    return min(stations, key=lambda x: len(x.name))

def init_real_trains_data():
    try:
        from py12306 import load_stations, get_stations_in_city, get_tickets
        load_stations()
        core_cities = [
            "北京", "上海", "广州", "深圳", "成都", "武汉", "西安",
            "杭州", "南京", "长沙", "重庆", "天津", "沈阳", "郑州"
        ]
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
        trains_with_orders = [order.train_id for order in Order.query.all()]
        deleted = Train.query.filter(Train.id.notin_(trains_with_orders)).delete()
        print(f"已删除 {deleted} 条无订单关联的旧车次")
        date_str = datetime.now().strftime('%Y-%m-%d')
        total_count = 0
        skipped_duplicate = 0
        from itertools import permutations
        for src_city, dst_city in permutations(core_cities, 2):
            if total_count > 1000:
                break
            src_station = city_station_map.get(src_city)
            dst_station = city_station_map.get(dst_city)
            if not src_station or not dst_station:
                continue
            print(f"正在查询 {src_city}({src_station.name}) → {dst_city}({dst_station.name}) ...")
            try:
                tickets = get_tickets(date=date_str, src=src_station.code, dst=dst_station.code)
            except Exception as e:
                print(f"查询 {src_city}→{dst_city} 失败: {e}")
                time.sleep(1)
                continue
            sorted_tickets = sorted(tickets, key=lambda x: x.depart)
            for t in sorted_tickets[:20]:
                existing = Train.query.filter_by(train_no=t.train).first()
                if existing:
                    skipped_duplicate += 1
                    continue
                depart_time_str = t.depart
                arrive_time_str = t.arrive
                start_datetime = datetime.strptime(f"{date_str} {depart_time_str}", '%Y-%m-%d %H:%M')
                arrive_datetime = datetime.strptime(f"{date_str} {arrive_time_str}", '%Y-%m-%d %H:%M')
                if arrive_datetime <= start_datetime:
                    arrive_datetime += timedelta(days=1)
                price = get_second_class_price(t.seats)
                available = get_total_available_seats(t.seats)
                src_province = infer_province(src_station.name)
                dst_province = infer_province(dst_station.name)
                src_with_province = f"（{src_province}）{src_station.name}" if src_province else src_station.name
                dst_with_province = f"（{dst_province}）{dst_station.name}" if dst_province else dst_station.name
                # 分配各席别座位数（总和不超过1000）
                total = min(available + 100, 1000)
                second = int(total * 0.7)
                first = int(total * 0.2)
                premium = total - second - first
                train = Train(
                    train_no=t.train,
                    start_station=src_with_province,
                    end_station=dst_with_province,
                    start_time=start_datetime,
                    arrival_time=arrive_datetime,
                    # price=price,   <-- 删除这一行
                    price_second=price,
                    price_first=price * 1.5,
                    price_premium=price * 2.0,
                    total_seats=total,
                    available_seats=available,
                    total_second=second,
                    total_first=first,
                    total_premium=premium
                )
                db.session.add(train)
                total_count += 1
                if total_count % 10 == 0:
                    db.session.commit()
            time.sleep(1)
        db.session.commit()
        print(f"抓取完成！新增车次: {total_count}，跳过重复车次: {skipped_duplicate}")
        generate_fallback_trains()
        return total_count > 0
    except Exception as e:
        db.session.rollback()
        print(f"全局抓取失败：{str(e)}")
        import traceback
        traceback.print_exc()
        generate_fallback_trains()
        return False

def init_train_seat_allocation():
    trains = Train.query.all()
    for train in trains:
        if train.total_second == 0 and train.total_first == 0 and train.total_premium == 0:
            total = train.total_seats
            if total <= 0:
                total = 500
            second = min(int(total * 0.7), 1000)
            first = min(int(total * 0.2), 1000 - second)
            premium = min(total - second - first, 1000 - second - first)
            train.total_second = second
            train.total_first = first
            train.total_premium = premium
            if train.price_second == 0:
                # 设置默认价格（二等座100元，一等座150，特等200）
                train.price_second = 100.0
                train.price_first = 150.0
                train.price_premium = 200.0
            db.session.add(train)
    db.session.commit()

# ------------------- 路由定义 -------------------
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
    results = []

    # 计算 min 和 max 日期字符串（用于前端日期选择器）
    today = datetime.now().date()
    min_date = today.strftime('%Y-%m-%d')
    max_date = (today + timedelta(days=14)).strftime('%Y-%m-%d')

    if start and end and date_str:
        try:
            travel_date = datetime.strptime(date_str, '%Y-%m-%d').date()
            if travel_date < today or travel_date > today + timedelta(days=14):
                flash('仅支持查询未来14天内的车次', 'warning')
                return render_template('index.html', results=results, start=start, end=end, date=date_str,
                                       min_date=min_date, max_date=max_date)
        except:
            flash('日期格式错误', 'danger')
            return render_template('index.html', results=results, start=start, end=end, date=date_str,
                                   min_date=min_date, max_date=max_date)

        trains = Train.query.filter(
            Train.start_station.like(f'%{start}%'),
            Train.end_station.like(f'%{end}%')
        ).all()
        for train in trains:
            daily = ensure_daily_train(train.id, travel_date)
            if not daily:
                continue
            seats_info = {
                'second': {'price': get_seat_price(train, 'second'), 'left': daily.seats_second},
                'first': {'price': get_seat_price(train, 'first'), 'left': daily.seats_first},
                'premium': {'price': get_seat_price(train, 'premium'), 'left': daily.seats_premium}
            }
            if any(info['left'] > 0 for info in seats_info.values()):
                results.append({
                    'train': train,
                    'seats': seats_info,
                    'travel_date': travel_date
                })

    return render_template('index.html', results=results, start=start, end=end, date=date_str,
                           min_date=min_date, max_date=max_date)

@app.route('/purchase/<int:train_id>', methods=['GET', 'POST'])
def purchase(train_id):
    if 'user_id' not in session or session.get('is_admin'):
        return redirect(url_for('login'))
    train = Train.query.get_or_404(train_id)
    user = User.query.get(session['user_id'])
    travel_date_str = request.args.get('date') or (request.form.get('travel_date') if request.method == 'POST' else '')
    seat_type = request.args.get('seat_type') or (request.form.get('seat_type') if request.method == 'POST' else '')
    if not travel_date_str or not seat_type:
        flash('请选择乘车日期和席别', 'warning')
        return redirect(url_for('search_trains'))
    try:
        travel_date = datetime.strptime(travel_date_str, '%Y-%m-%d').date()
    except:
        flash('日期格式错误', 'danger')
        return redirect(url_for('search_trains'))
    today = datetime.now().date()
    if travel_date < today or travel_date > today + timedelta(days=14):
        flash('仅支持购买未来14天内的车票', 'danger')
        return redirect(url_for('search_trains'))
    daily = ensure_daily_train(train.id, travel_date)
    if not daily:
        flash('车次当日信息错误', 'danger')
        return redirect(url_for('search_trains'))
    price = get_seat_price(train, seat_type)
    left = 0
    if seat_type == 'second':
        left = daily.seats_second
    elif seat_type == 'first':
        left = daily.seats_first
    elif seat_type == 'premium':
        left = daily.seats_premium
    else:
        flash('无效席别', 'danger')
        return redirect(url_for('search_trains'))
    if request.method == 'POST':
        order_id, msg = purchase_ticket(user.id, train.id, seat_type, travel_date)
        if order_id:
            flash(f'购票成功！订单号：{order_id}', 'success')
            return redirect(url_for('my_orders'))
        else:
            flash(f'购票失败：{msg}', 'danger')
            return redirect(url_for('search_trains'))
    return render_template('purchase.html', train=train, user_balance=user.balance,
                           travel_date=travel_date, seat_type=seat_type, price=price, left=left)

@app.route('/orders')
def my_orders():
    if 'user_id' not in session or session.get('is_admin'):
        return redirect(url_for('login'))
    user_id = session['user_id']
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

    current_train = Train.query.get(order.train_id)
    def strip_province(station):
        return station.split('）')[-1] if '）' in station else station
    original_start = strip_province(current_train.start_station)
    original_end = strip_province(current_train.end_station)

    if request.method == 'POST':
        new_train_id = request.form.get('new_train_id')
        new_date_str = request.form.get('new_date')
        new_seat_type = request.form.get('new_seat_type')
        if not new_train_id or not new_date_str or not new_seat_type:
            flash('请完整填写改签信息', 'danger')
            return redirect(url_for('change_ticket', order_id=order_id))
        try:
            new_date = datetime.strptime(new_date_str, '%Y-%m-%d').date()
            today = datetime.now().date()
            if new_date < today or new_date > today + timedelta(days=14):
                raise Exception('改签日期超出允许范围')
            refund_amount, refund_msg = refund_order(order_id)
            if refund_msg != 'success':
                raise Exception(f'原票退票失败：{refund_msg}')
            new_order_id, purchase_msg = purchase_ticket(
                session['user_id'], int(new_train_id), new_seat_type, new_date
            )
            if not new_order_id:
                raise Exception(f'新车次购票失败：{purchase_msg}')
            flash(f'改签成功！原票已退{refund_amount:.2f}元，新订单已生成', 'success')
            return redirect(url_for('my_orders'))
        except Exception as e:
            db.session.rollback()
            flash(f'改签失败：{str(e)}', 'danger')
            return redirect(url_for('change_ticket', order_id=order_id))

    else:  # GET
        candidate_trains = Train.query.filter(
            Train.id != order.train_id,
            Train.start_station.like(f'%{original_start}%'),
            Train.end_station.like(f'%{original_end}%')
        ).all()
        today = datetime.now().date()
        future_dates = [today + timedelta(days=i) for i in range(1, 15)]
        valid_trains = []
        for t in candidate_trains:
            for d in future_dates:
                daily = ensure_daily_train(t.id, d)
                if daily and (daily.seats_second > 0 or daily.seats_first > 0 or daily.seats_premium > 0):
                    valid_trains.append(t)
                    break
        valid_trains = valid_trains[:20]
        min_date = today.strftime('%Y-%m-%d')
        max_date = (today + timedelta(days=14)).strftime('%Y-%m-%d')

        return render_template(
            'change_ticket.html',
            order=order,
            current_train=current_train,
            trains=valid_trains,
            original_start=original_start,
            original_end=original_end,
            min_date=min_date,
            max_date=max_date
        )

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
        total = int(data['total_seats'])
        # 分配各席别座位数，总和不超过1000
        second = min(int(total * 0.7), 1000)
        first = min(int(total * 0.2), 1000 - second)
        premium = min(total - second - first, 1000 - second - first)
        price_second = float(data['price'])
        price_first = price_second * 1.5
        price_premium = price_second * 2.0
        train = Train(
            train_no=data['train_no'],
            start_station=data['start_station'],
            end_station=data['end_station'],
            start_time=start_time,
            arrival_time=arrival_time,
            price=price_second,
            price_second=price_second,
            price_first=price_first,
            price_premium=price_premium,
            total_seats=total,
            available_seats=total,
            total_second=second,
            total_first=first,
            total_premium=premium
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
        travel_date = datetime.strptime(date_str, '%Y-%m-%d').date()
        if travel_date < datetime.now().date() or travel_date > datetime.now().date() + timedelta(days=14):
            flash('仅支持查询未来14天内的换乘方案', 'warning')
            return render_template('transfer.html', transfers=None, start=start, end=end, date=date_str)
    except:
        travel_date = datetime.now().date()
    from_trains = []
    all_trains_start = Train.query.filter(Train.start_station.like(f'%{start}%')).all()
    for t in all_trains_start:
        daily = ensure_daily_train(t.id, travel_date)
        if daily and (daily.seats_second > 0 or daily.seats_first > 0 or daily.seats_premium > 0):
            from_trains.append(t)
    to_trains = []
    all_trains_end = Train.query.filter(Train.end_station.like(f'%{end}%')).all()
    for t in all_trains_end:
        daily = ensure_daily_train(t.id, travel_date)
        if daily and (daily.seats_second > 0 or daily.seats_first > 0 or daily.seats_premium > 0):
            to_trains.append(t)
    to_by_start = {}
    for t in to_trains:
        to_by_start.setdefault(t.start_station, []).append(t)
    transfers = []
    for t1 in from_trains:
        mid = t1.end_station
        if mid in to_by_start:
            for t2 in to_by_start[mid]:
                wait = (t2.start_time - t1.arrival_time).total_seconds() / 60
                if 30 <= wait <= 360:
                    transfers.append({
                        'first': t1,
                        'second': t2,
                        'wait_minutes': int(wait)
                    })
    transfers.sort(key=lambda x: x['wait_minutes'])
    transfers = transfers[:10]
    return render_template('transfer.html', transfers=transfers, start=start, end=end, date=date_str)

@app.route('/purchase_transfer', methods=['POST'])
def purchase_transfer():
    """一次性购买换乘方案中的两程车票"""
    if 'user_id' not in session or session.get('is_admin'):
        return redirect(url_for('login'))

    # 获取表单数据
    train1_id = request.form.get('train1_id')
    train2_id = request.form.get('train2_id')
    travel_date_str = request.form.get('travel_date')
    seat_type1 = request.form.get('seat_type1', 'second')
    seat_type2 = request.form.get('seat_type2', 'second')

    if not all([train1_id, train2_id, travel_date_str]):
        flash('缺少必要参数', 'danger')
        return redirect(url_for('transfer_search'))

    try:
        travel_date = datetime.strptime(travel_date_str, '%Y-%m-%d').date()
    except:
        flash('日期格式错误', 'danger')
        return redirect(url_for('transfer_search'))

    user_id = session['user_id']

    # 使用事务原子性购买两程
    try:
        # 第一程
        order1_id, msg1 = purchase_ticket(user_id, int(train1_id), seat_type1, travel_date)
        if not order1_id:
            raise Exception(f'第一程购票失败：{msg1}')
        # 第二程
        order2_id, msg2 = purchase_ticket(user_id, int(train2_id), seat_type2, travel_date)
        if not order2_id:
            # 若第二程失败，需要回滚第一程（手动退票）
            refund_order(order1_id)  # 回滚第一程
            raise Exception(f'第二程购票失败：{msg2}')
        db.session.commit()
        flash(f'联程购票成功！订单号：{order1_id} 和 {order2_id}', 'success')
    except Exception as e:
        db.session.rollback()
        flash(f'联程购票失败：{str(e)}', 'danger')
    return redirect(url_for('my_orders'))


@app.route('/purchase_multi/<int:train_id>', methods=['POST'])
def purchase_multi(train_id):
    if 'user_id' not in session or session.get('is_admin'):
        return redirect(url_for('login'))

    train = Train.query.get_or_404(train_id)
    travel_date_str = request.form.get('travel_date')
    seat_type = request.form.get('seat_type')
    passenger_usernames = request.form.getlist('passenger_username[]')
    passenger_passwords = request.form.getlist('passenger_password[]')

    if not travel_date_str or not seat_type:
        flash('缺少必要参数', 'danger')
        return redirect(url_for('search_trains'))

    try:
        travel_date = datetime.strptime(travel_date_str, '%Y-%m-%d').date()
    except:
        flash('日期格式错误', 'danger')
        return redirect(url_for('search_trains'))

    # 验证乘客列表（每个乘客需为有效用户）
    passengers = []
    current_user = User.query.get(session['user_id'])

    # 先添加当前登录用户（如果前端未包含，自动添加一次）
    current_included = any(u == current_user.username for u in passenger_usernames)
    if not current_included:
        # 当前用户无需密码验证（但为了统一逻辑，可要求密码，此处简化）
        passengers.append(current_user)

    for i in range(len(passenger_usernames)):
        username = passenger_usernames[i]
        password = passenger_passwords[i]
        if not username or not password:
            continue
        user = User.query.filter_by(username=username, password=password).first()
        if not user:
            flash(f'乘客 {username} 账号或密码错误', 'danger')
            return redirect(url_for('purchase', train_id=train_id, date=travel_date_str, seat_type=seat_type))
        if user.id in [p.id for p in passengers]:
            continue
        passengers.append(user)

    if len(passengers) > 8:
        flash('一次最多为8人购票', 'danger')
        return redirect(url_for('purchase', train_id=train_id, date=travel_date_str, seat_type=seat_type))

    # 批量购票（事务）
    order_ids = []
    errors = []
    try:
        for user in passengers:
            order_id, msg = purchase_ticket(user.id, train.id, seat_type, travel_date)
            if not order_id:
                errors.append(f"{user.real_name}({user.username}): {msg}")
            else:
                order_ids.append(order_id)
        if errors:
            # 回滚已成功的订单
            for oid in order_ids:
                refund_order(oid)
            raise Exception('; '.join(errors))
        db.session.commit()
        flash(f'批量购票成功！共为 {len(order_ids)} 人出票', 'success')
    except Exception as e:
        db.session.rollback()
        flash(f'批量购票失败：{str(e)}', 'danger')
    return redirect(url_for('my_orders'))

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

# ------------------- 初始化数据库与数据 -------------------
with app.app_context():
    db.create_all()
    # 创建管理员账号
    if not User.query.filter_by(username='admin').first():
        admin = User(username='admin', password='admin123', real_name='管理员',
                     id_card='11010119900307663X', phone='13800000000',
                     bank_card='6222000000000000000', balance=0, is_admin=True)
        db.session.add(admin)
    # 系统参数
    if not SysConfig.query.filter_by(key='refund_rate').first():
        db.session.add(SysConfig(key='refund_rate', value='0.05'))
    # 初始化现有车次的席别座位数
    init_train_seat_allocation()
    # 如果车次为空则尝试抓取真实数据，否则使用示例
    if Train.query.count() == 0:
        if not init_real_trains_data():
            # 降级方案：添加示例车次并分配席别
            now = datetime.now()
            base_date = now.replace(hour=8, minute=0, second=0, microsecond=0)
            trains_data = [
                ('G101', '北京', '上海', base_date, base_date + timedelta(hours=5), 553, 500),
                ('G102', '上海', '北京', base_date + timedelta(hours=10), base_date + timedelta(hours=15), 553, 500),
                ('K521', '广州', '成都', base_date + timedelta(days=1, hours=9),
                 base_date + timedelta(days=1, hours=21), 238, 300),
                ('T202', '武汉', '西安', base_date + timedelta(hours=14), base_date + timedelta(hours=19), 180, 200)
            ]
            for tn, start, end, st, ar, price, seats in trains_data:
                total = min(seats, 1000)
                second = int(total * 0.7)
                first = int(total * 0.2)
                premium = total - second - first
                train = Train(
                    train_no=tn,
                    start_station=start,
                    end_station=end,
                    start_time=st,
                    arrival_time=ar,
                    # price=price,   <-- 删除
                    price_second=price,
                    price_first=price * 1.5,
                    price_premium=price * 2.0,
                    total_seats=total,
                    available_seats=total,
                    total_second=second,
                    total_first=first,
                    total_premium=premium
                )
                db.session.add(train)
            db.session.commit()
    db.session.commit()

if __name__ == '__main__':
    app.run(debug=True)