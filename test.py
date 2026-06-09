from py12306 import load_stations, Station

def list_all_stations():
    load_stations()
    # stations 是一个字典，键是站点代号，值是站点名称
    all_stations = {code: name for code, name in Station.items()}
    return all_stations

# 使用函数查看所有站点
all_stations = list_all_stations()
for code, name in all_stations.items():
    print(f"Code: {code}, Name: {name}")