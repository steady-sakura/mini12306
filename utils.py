# utils.py (完整修改后)
from datetime import datetime, timedelta, date   # 添加 timedelta 和 date
# 或者
from datetime import datetime, timedelta
from datetime import date   # 根据已有导入调整
import re
from datetime import datetime, date
from models import db, User, Order, Train, SysConfig, DailyTrain

def validate_id_card(id_card):
    # 简单校验，实际可放开或加强
    return True

def get_refund_rate():
    config = SysConfig.query.filter_by(key='refund_rate').first()
    return float(config.value) if config else 0.05

def get_seat_price(train, seat_type):
    """根据席别返回价格（不再依赖 train.price）"""
    if seat_type == 'second':
        return train.price_second
    elif seat_type == 'first':
        return train.price_first
    elif seat_type == 'premium':
        return train.price_premium
    else:
        return train.price_second   # 默认二等座

def ensure_daily_train(train_id, travel_date):
    """确保某车次在某日的 DailyTrain 存在，若没有则根据 Train 的总座位数初始化"""
    daily = DailyTrain.query.filter_by(train_id=train_id, travel_date=travel_date).first()
    if not daily:
        train = Train.query.get(train_id)
        if not train:
            return None
        daily = DailyTrain(
            train_id=train.id,
            travel_date=travel_date,
            seats_second=train.total_second,
            seats_first=train.total_first,
            seats_premium=train.total_premium
        )
        db.session.add(daily)
        db.session.commit()
    return daily

def refund_order(order_id):
    """退票，退还余额并恢复对应日期的对应席别余票"""
    order = Order.query.get(order_id)
    if not order or order.status != 'paid':
        return None, "订单状态错误或已退票"
    train = Train.query.get(order.train_id)
    user = User.query.get(order.user_id)
    rate = get_refund_rate()
    refund_amount = order.ticket_price * (1 - rate)

    try:
        # 恢复每日余票
        daily = ensure_daily_train(train.id, order.travel_date)
        if not daily:
            return None, "每日余票记录不存在"
        if order.seat_type == 'second':
            daily.seats_second += 1
        elif order.seat_type == 'first':
            daily.seats_first += 1
        elif order.seat_type == 'premium':
            daily.seats_premium += 1
        else:
            return None, "未知席别"

        user.balance += refund_amount
        order.status = 'cancelled'
        db.session.commit()
        return refund_amount, "success"
    except Exception as e:
        db.session.rollback()
        return None, str(e)

# utils.py (修改 purchase_ticket 函数)

def purchase_ticket(user_id, train_id, seat_type, travel_date):
    """
    购票，扣除余额和对应每日余票，生成订单
    限制：
    1. 同一车次同一天不可重复购买
    2. 同一天相同起终点不可重复购买
    3. 出发时间与已有订单时间区间冲突则拒绝
    4. 到达时间与已有订单时间区间冲突则拒绝
    """
    user = User.query.get(user_id)
    train = Train.query.get(train_id)
    if not user or not train:
        return None, "用户或车次不存在"

    # 日期限制：未来14天内
    today = datetime.now().date()
    if travel_date < today or travel_date > today + timedelta(days=14):
        return None, "仅支持购买未来14天内的车票"

    # 1. 同一车次同一天重复购票检查
    existing_same = Order.query.filter(
        Order.user_id == user_id,
        Order.train_id == train_id,
        Order.travel_date == travel_date,
        Order.status == 'paid'
    ).first()
    if existing_same:
        return None, "您已购买该车次当日车票，不可重复购买"

    # 辅助函数：去掉省份前缀
    def core_station(station_name):
        return station_name.split('）')[-1] if '）' in station_name else station_name

    current_start = core_station(train.start_station)
    current_end = core_station(train.end_station)
    current_depart = train.start_time.time()
    current_arrive = train.arrival_time.time()

    # 2. 查询当天所有有效订单，进行起终点和时间冲突检查
    existing_orders = Order.query.filter(
        Order.user_id == user_id,
        Order.travel_date == travel_date,
        Order.status == 'paid'
    ).all()

    for order in existing_orders:
        existing_train = Train.query.get(order.train_id)
        if not existing_train:
            continue

        existing_start = core_station(existing_train.start_station)
        existing_end = core_station(existing_train.end_station)

        # 起终点完全相同 -> 拒绝
        if current_start == existing_start and current_end == existing_end:
            return None, f"您当天已购买相同起终点（{current_start}→{current_end}）的车票，不可重复购买"

        existing_depart = existing_train.start_time.time()
        existing_arrive = existing_train.arrival_time.time()

        def time_conflict(cur, dep, arr):
            """判断时间点 cur 是否在 [dep, arr] 区间内（处理跨天）"""
            if arr >= dep:
                return dep <= cur <= arr
            else:
                # 跨天区间： [dep, 24:00) ∪ [00:00, arr]
                return cur >= dep or cur <= arr

        # 出发时间冲突
        if time_conflict(current_depart, existing_depart, existing_arrive):
            return None, f"您的出发时间与已有订单（车次 {existing_train.train_no}）时间冲突，请选择其他时间"

        # 到达时间冲突
        if time_conflict(current_arrive, existing_depart, existing_arrive):
            return None, f"您的到达时间与已有订单（车次 {existing_train.train_no}）时间冲突，请选择其他时间"

    # 3. 每日余票检查
    daily = ensure_daily_train(train.id, travel_date)
    if not daily:
        return None, "每日余票初始化失败"

    # 4. 席别余票检查
    if seat_type == 'second':
        if daily.seats_second <= 0:
            return None, "二等座余票不足"
    elif seat_type == 'first':
        if daily.seats_first <= 0:
            return None, "一等座余票不足"
    elif seat_type == 'premium':
        if daily.seats_premium <= 0:
            return None, "特等座余票不足"
    else:
        return None, "无效席别"

    price = get_seat_price(train, seat_type)
    if user.balance < price:
        return None, "余额不足"

    # 5. 执行购票
    try:
        user.balance -= price
        if seat_type == 'second':
            daily.seats_second -= 1
        elif seat_type == 'first':
            daily.seats_first -= 1
        else:
            daily.seats_premium -= 1

        order = Order(
            user_id=user.id,
            train_id=train.id,
            ticket_price=price,
            seat_type=seat_type,
            travel_date=travel_date,
            status='paid'
        )
        db.session.add(order)
        db.session.commit()
        return order.id, "success"
    except Exception as e:
        db.session.rollback()
        return None, str(e)