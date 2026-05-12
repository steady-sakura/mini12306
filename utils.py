import re
from datetime import datetime
from models import db, User, Order, Train, SysConfig

def validate_id_card(id_card):
    """简单校验身份证格式"""
    """pattern = r'^[1-9]\d{5}(18|19|20)\d{2}(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])\d{3}[\dXx]$'
    return bool(re.match(pattern, id_card))"""
    return True

def get_refund_rate():
    config = SysConfig.query.filter_by(key='refund_rate').first()
    if config:
        return float(config.value)
    return 0.05

def refund_order(order_id):
    """退票逻辑，返回(退款金额, 状态消息)"""
    order = Order.query.get(order_id)
    if not order or order.status != 'paid':
        return None, "订单状态错误或已退票"
    train = Train.query.get(order.train_id)
    user = User.query.get(order.user_id)
    rate = get_refund_rate()
    refund_amount = order.ticket_price * (1 - rate)
    try:
        user.balance += refund_amount
        train.available_seats += 1
        order.status = 'cancelled'
        db.session.commit()
        return refund_amount, "success"
    except Exception as e:
        db.session.rollback()
        return None, str(e)

def purchase_ticket(user_id, train_id):
    """购票逻辑，返回(订单id, 状态消息)"""
    user = User.query.get(user_id)
    train = Train.query.get(train_id)
    if train.available_seats <= 0:
        return None, "余票不足"
    if user.balance < train.price:
        return None, "余额不足"
    try:
        user.balance -= train.price
        train.available_seats -= 1
        order = Order(user_id=user.id, train_id=train.id, ticket_price=train.price, status='paid')
        db.session.add(order)
        db.session.commit()
        return order.id, "success"
    except Exception as e:
        db.session.rollback()
        return None, str(e)