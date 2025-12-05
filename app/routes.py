from flask import Blueprint, render_template, request
from flask_login import login_required, current_user
from .models import SystemSetting
from .crawler import BaiduCrawler

bp = Blueprint('main', __name__)

@bp.context_processor
def inject_settings():
    app_name_setting = SystemSetting.query.filter_by(key='app_name').first()
    return dict(site_name=app_name_setting.value if app_name_setting else '舆情系统')

@bp.route('/')
@login_required
def index():
    keyword = request.args.get('keyword', '成都') # 默认搜索成都
    crawler = BaiduCrawler()
    news_list = crawler.fetch_data(keyword, max_count=20)
    return render_template('index.html', news_list=news_list, keyword=keyword)



