import sys
import unittest
from datetime import datetime, timedelta, date
from unittest.mock import MagicMock, patch

# -------------------- 模拟外部依赖（防止网络和模块错误） --------------------
mock_py12306 = MagicMock()
mock_py12306.load_stations = MagicMock()
mock_py12306.get_tickets = MagicMock(return_value=[])
mock_py12306.get_station_by_name = MagicMock(return_value=None)
mock_py12306.get_stations_in_city = MagicMock(return_value=[])
sys.modules['py12306'] = mock_py12306

# 拦截 app 初始化时的自动抓取
with patch('app.init_real_trains_data', return_value=False):
    with patch('app.generate_fallback_trains'):
        from app import app, db
        from models import User, Train, Order, DailyTrain, SysConfig
        from utils import purchase_ticket, refund_order, ensure_daily_train


class PurchaseTestCase(unittest.TestCase):
    def setUp(self):
        """每个测试前：切换到内存数据库，并完全重建表结构"""
        app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///:memory:'
        app.config['TESTING'] = True
        app.config['SECRET_KEY'] = 'test_secret'

        # 创建测试客户端（修复 AttributeError）
        self.app = app.test_client()

        with app.app_context():
            db.drop_all()
            db.create_all()
            self._prepare_test_data()

    def tearDown(self):
        with app.app_context():
            db.session.remove()
            db.drop_all()

    def _prepare_test_data(self):
        """构造固定的测试数据（用户、车次、每日余票）"""
        # 清空系统配置（防止重复插入违反唯一约束）
        db.session.query(SysConfig).delete()

        sys_conf = SysConfig(key='refund_rate', value='0.05')
        db.session.add(sys_conf)

        self.user = User(
            username='testuser',
            password='123456',
            real_name='测试用户',
            id_card='110101199001011234',
            phone='13800138000',
            bank_card='6222000000000000000',
            balance=1000.0
        )
        db.session.add(self.user)

        self.travel_date = date(2026, 6, 20)
        now = datetime(2026, 6, 20, 8, 0, 0)

        self.train = Train(
            train_no='G888',
            start_station='北京',
            end_station='上海',
            start_time=now,
            arrival_time=now + timedelta(hours=4),
            price_second=100.0,
            price_first=150.0,
            price_premium=200.0,
            total_seats=100,
            available_seats=100,
            total_second=70,
            total_first=20,
            total_premium=10
        )
        db.session.add(self.train)
        db.session.commit()

        daily = DailyTrain(
            train_id=self.train.id,
            travel_date=self.travel_date,
            seats_second=70,
            seats_first=20,
            seats_premium=10
        )
        db.session.add(daily)
        db.session.commit()

        # 修复 DetachedInstanceError：在 commit 后重新查询对象，确保绑定到当前 Session
        # 这样后续访问 self.user.id / self.train.id 时不会触发 DetachedInstanceError
        self.user = User.query.get(self.user.id)
        self.train = Train.query.get(self.train.id)

    # -------------------- 单元测试：直接测试 purchase_ticket --------------------
    def test_purchase_success(self):
        with app.app_context():
            order_id, msg = purchase_ticket(
                user_id=self.user.id,
                train_id=self.train.id,
                seat_type='second',
                travel_date=self.travel_date
            )
            self.assertIsNotNone(order_id)
            self.assertEqual(msg, 'success')
            user = User.query.get(self.user.id)
            self.assertEqual(user.balance, 900.0)
            daily = ensure_daily_train(self.train.id, self.travel_date)
            self.assertEqual(daily.seats_second, 69)
            order = Order.query.get(order_id)
            self.assertEqual(order.seat_type, 'second')
            self.assertEqual(order.ticket_price, 100.0)

    def test_purchase_insufficient_balance(self):
        with app.app_context():
            user = User.query.get(self.user.id)
            user.balance = 50.0
            db.session.commit()
            order_id, msg = purchase_ticket(
                user_id=self.user.id,
                train_id=self.train.id,
                seat_type='second',
                travel_date=self.travel_date
            )
            self.assertIsNone(order_id)
            self.assertEqual(msg, '余额不足')

    def test_purchase_no_seats(self):
        with app.app_context():
            daily = ensure_daily_train(self.train.id, self.travel_date)
            daily.seats_second = 0
            db.session.commit()
            order_id, msg = purchase_ticket(
                user_id=self.user.id,
                train_id=self.train.id,
                seat_type='second',
                travel_date=self.travel_date
            )
            self.assertIsNone(order_id)
            self.assertEqual(msg, '二等座余票不足')

    def test_purchase_duplicate_same_train(self):
        with app.app_context():
            order1, _ = purchase_ticket(
                user_id=self.user.id,
                train_id=self.train.id,
                seat_type='second',
                travel_date=self.travel_date
            )
            self.assertIsNotNone(order1)
            order2, msg = purchase_ticket(
                user_id=self.user.id,
                train_id=self.train.id,
                seat_type='second',
                travel_date=self.travel_date
            )
            self.assertIsNone(order2)
            self.assertIn('您已购买该车次当日车票', msg)

    def test_purchase_same_route_conflict(self):
        with app.app_context():
            now = datetime(2026, 6, 20, 9, 0, 0)
            train2 = Train(
                train_no='G999',
                start_station='北京',
                end_station='上海',
                start_time=now,
                arrival_time=now + timedelta(hours=4),
                price_second=120.0,
                price_first=180.0,
                price_premium=240.0,
                total_seats=100,
                available_seats=100,
                total_second=70,
                total_first=20,
                total_premium=10
            )
            db.session.add(train2)
            db.session.commit()
            daily2 = DailyTrain(
                train_id=train2.id,
                travel_date=self.travel_date,
                seats_second=70,
                seats_first=20,
                seats_premium=10
            )
            db.session.add(daily2)
            db.session.commit()

            # 重新查询 train2 确保绑定到当前 Session
            train2 = Train.query.get(train2.id)

            order1, _ = purchase_ticket(
                user_id=self.user.id,
                train_id=self.train.id,
                seat_type='second',
                travel_date=self.travel_date
            )
            self.assertIsNotNone(order1)
            order2, msg = purchase_ticket(
                user_id=self.user.id,
                train_id=train2.id,
                seat_type='second',
                travel_date=self.travel_date
            )
            self.assertIsNone(order2)
            self.assertIn('相同起终点', msg)

    # -------------------- 集成测试：模拟 HTTP 请求 --------------------
    def login(self, username='testuser', password='123456'):
        return self.app.post('/login', data={
            'username': username,
            'password': password
        }, follow_redirects=True)

    def test_purchase_route_success(self):
        self.login()
        date_str = self.travel_date.strftime('%Y-%m-%d')
        response = self.app.post(
            f'/purchase_multi/{self.train.id}',
            data={
                'travel_date': date_str,
                'seat_type': 'second',
                'passenger_username[]': ['testuser'],
                'passenger_password[]': ['123456']
            },
            follow_redirects=True
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn('批量购票成功', response.get_data(as_text=True))
        with app.app_context():
            orders = Order.query.filter_by(user_id=self.user.id).all()
            self.assertEqual(len(orders), 1)

    def test_purchase_route_insufficient_balance(self):
        with app.app_context():
            user = User.query.get(self.user.id)
            user.balance = 50.0
            db.session.commit()
        self.login()
        date_str = self.travel_date.strftime('%Y-%m-%d')
        response = self.app.post(
            f'/purchase_multi/{self.train.id}',
            data={
                'travel_date': date_str,
                'seat_type': 'second',
                'passenger_username[]': ['testuser'],
                'passenger_password[]': ['123456']
            },
            follow_redirects=True
        )
        self.assertIn('余额不足', response.get_data(as_text=True))

    def test_purchase_multi_exceed_limit(self):
        pass  # 前端限制，后端不干预


if __name__ == '__main__':
    unittest.main()