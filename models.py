from flask_sqlalchemy import SQLAlchemy
from datetime import datetime

db = SQLAlchemy()

class User(db.Model):
    __tablename__ = 'users'
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    password = db.Column(db.String(120), nullable=False)
    real_name = db.Column(db.String(50), nullable=False)
    id_card = db.Column(db.String(18), unique=True, nullable=False)
    phone = db.Column(db.String(11), unique=True, nullable=False)
    bank_card = db.Column(db.String(20), nullable=False)
    balance = db.Column(db.Float, default=5000.0)
    is_admin = db.Column(db.Boolean, default=False)


class Train(db.Model):
    __tablename__ = 'trains'
    id = db.Column(db.Integer, primary_key=True)
    train_no = db.Column(db.String(20), unique=True, nullable=False)
    start_station = db.Column(db.String(100), nullable=False)  # 加长字段支持省份前缀
    end_station = db.Column(db.String(100), nullable=False)
    start_time = db.Column(db.DateTime, nullable=False)
    arrival_time = db.Column(db.DateTime, nullable=False)

    # 席别价格
    price_second = db.Column(db.Float, nullable=False, default=0.0)  # 二等座
    price_first = db.Column(db.Float, nullable=False, default=0.0)  # 一等座
    price_premium = db.Column(db.Float, nullable=False, default=0.0)  # 特等座/商务座


    # 席别余票（针对当天，这里保留基础总量，实际每日余票将由 DailyTrain 管理）
    # 为了简化迁移，这里仍保留 total_seats/available_seats 作为默认值，但后续购票将使用 DailyTrain
    total_seats = db.Column(db.Integer, nullable=False)
    available_seats = db.Column(db.Integer, nullable=False)  # 可保留作为二等座余量的后备

    # 新增字段：各席别的总座位数（用于初始化每日余票）
    total_second = db.Column(db.Integer, nullable=False, default=0)
    total_first = db.Column(db.Integer, nullable=False, default=0)
    total_premium = db.Column(db.Integer, nullable=False, default=0)

class Order(db.Model):
    __tablename__ = 'orders'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    train_id = db.Column(db.Integer, db.ForeignKey('trains.id'), nullable=False)
    order_date = db.Column(db.DateTime, default=datetime.now)
    status = db.Column(db.String(20), default='paid')
    ticket_price = db.Column(db.Float, nullable=False)
    # 新增字段
    seat_type = db.Column(db.String(20), nullable=False, default='second')   # second, first, premium
    travel_date = db.Column(db.Date, nullable=False)  # 乘车日期

class SysConfig(db.Model):
    __tablename__ = 'sys_config'
    id = db.Column(db.Integer, primary_key=True)
    key = db.Column(db.String(50), unique=True, nullable=False)
    value = db.Column(db.String(200), nullable=False)

# 管理余票
class DailyTrain(db.Model):
    __tablename__ = 'daily_trains'
    id = db.Column(db.Integer, primary_key=True)
    train_id = db.Column(db.Integer, db.ForeignKey('trains.id'), nullable=False)
    travel_date = db.Column(db.Date, nullable=False)
    seats_second = db.Column(db.Integer, nullable=False, default=0)
    seats_first = db.Column(db.Integer, nullable=False, default=0)
    seats_premium = db.Column(db.Integer, nullable=False, default=0)
    train = db.relationship('Train', backref=db.backref('daily_records', lazy=True))
    __table_args__ = (db.UniqueConstraint('train_id', 'travel_date', name='unique_train_date'),)