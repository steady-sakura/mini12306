from flask import Flask, render_template, request, redirect, url_for, session, flash, jsonify
from datetime import datetime, timedelta
from models import db, User, Train, Order, SysConfig
from utils import validate_id_card, refund_order, purchase_ticket, get_refund_rate
""""""
""""""
app = Flask(__name__)
app.config['SECRET_KEY'] = 'mini12306_secret_key_2024'
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///mini12306.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
db.init_app(app)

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
    # 示例车次
    if Train.query.count() == 0:
        now = datetime.now()
        base_date = now.replace(hour=8, minute=0, second=0, microsecond=0)
        trains_data = [
            ('G101', '北京', '上海', base_date, base_date + timedelta(hours=5), 553, 500),
            ('G102', '上海', '北京', base_date + timedelta(hours=10), base_date + timedelta(hours=15), 553, 500),
            ('K521', '广州', '成都', base_date + timedelta(days=1, hours=9), base_date + timedelta(days=1, hours=21), 238, 300),
            ('T202', '武汉', '西安', base_date + timedelta(hours=14), base_date + timedelta(hours=19), 180, 200)
        ]
        for tn, start, end, st, ar, price, seats in trains_data:
            train = Train(train_no=tn, start_station=start, end_station=end,
                          start_time=st, arrival_time=ar, price=price,
                          total_seats=seats, available_seats=seats)
            db.session.add(train)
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
            Train.start_station == start,
            Train.end_station == end,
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
    orders = db.session.query(Order, Train).join(Train, Order.train_id == Train.id).filter(Order.user_id == user_id, Order.status == 'paid').all()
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
    if Order.query.filter_by(train_id=train_id).first():
        flash('该车次已有订单，无法删除', 'danger')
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

if __name__ == '__main__':
    app.run(debug=True)