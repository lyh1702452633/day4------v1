from flask import Blueprint, render_template, request, flash, redirect, url_for, jsonify
from flask_login import login_required, current_user
from functools import wraps
from .models import User, Role, SystemSetting, CollectionRule, CollectedItem, NewPolicy, AIEngine, db
from lxml import html as lhtml
import json
import requests
from datetime import datetime

bp = Blueprint('admin', __name__, url_prefix='/admin')

def admin_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not current_user.is_authenticated or not current_user.is_admin:
            flash('您没有权限访问该页面')
            return redirect(url_for('main.index'))
        return f(*args, **kwargs)
    return decorated_function

@bp.route('/')
@login_required
@admin_required
def index():
    return render_template('admin/index.html')

@bp.route('/users')
@login_required
@admin_required
def users():
    users = User.query.all()
    roles = Role.query.all()
    return render_template('admin/users.html', users=users, roles=roles)

@bp.route('/users/add', methods=['POST'])
@login_required
@admin_required
def add_user():
    username = request.form.get('username')
    password = request.form.get('password')
    role_id = request.form.get('role_id')
    
    if User.query.filter_by(username=username).first():
        flash('用户名已存在')
    else:
        user = User(username=username, role_id=role_id)
        user.set_password(password)
        db.session.add(user)
        db.session.commit()
        flash('用户添加成功')
    return redirect(url_for('admin.users'))

@bp.route('/users/delete/<int:id>')
@login_required
@admin_required
def delete_user(id):
    user = User.query.get_or_404(id)
    if user.username == 'admin':
        flash('不能删除超级管理员')
    else:
        db.session.delete(user)
        db.session.commit()
        flash('用户删除成功')
    return redirect(url_for('admin.users'))

@bp.route('/settings', methods=['GET', 'POST'])
@login_required
@admin_required
def settings():
    if request.method == 'POST':
        app_name = request.form.get('app_name')
        
        setting = SystemSetting.query.filter_by(key='app_name').first()
        if not setting:
            setting = SystemSetting(key='app_name')
            db.session.add(setting)
        
        setting.value = app_name
        db.session.commit()
        flash('设置已更新')
        
    app_name = SystemSetting.query.filter_by(key='app_name').first()
    return render_template('admin/settings.html', app_name=app_name.value if app_name else '')

@bp.route('/collect/rules')
@login_required
@admin_required
def collect_rules():
    rules = CollectionRule.query.all()
    return render_template('admin/collect_rules.html', rules=rules)

@bp.route('/collect/rules/add', methods=['GET', 'POST'])
@login_required
@admin_required
def collect_rule_add():
    if request.method == 'POST':
        site_name = request.form.get('site_name')
        site_identifier = request.form.get('site_identifier')
        title_xpath = request.form.get('title_xpath')
        content_xpath = request.form.get('content_xpath')
        request_headers = request.form.get('request_headers')
        
        if CollectionRule.query.filter_by(site_identifier=site_identifier).first():
            flash('域名/标识已存在')
        else:
            rule = CollectionRule(
                site_name=site_name,
                site_identifier=site_identifier,
                title_xpath=title_xpath,
                content_xpath=content_xpath,
                request_headers=request_headers
            )
            db.session.add(rule)
            db.session.commit()
            flash('规则添加成功')
            return redirect(url_for('admin.collect_rules'))
            
    return render_template('admin/collect_rule_form.html', rule=None)

@bp.route('/collect/rules/edit/<int:id>', methods=['GET', 'POST'])
@login_required
@admin_required
def collect_rule_edit(id):
    rule = CollectionRule.query.get_or_404(id)
    if request.method == 'POST':
        site_name = request.form.get('site_name')
        site_identifier = request.form.get('site_identifier')
        
        # 检查标识是否变更且冲突
        if site_identifier != rule.site_identifier:
             if CollectionRule.query.filter_by(site_identifier=site_identifier).first():
                flash('域名/标识已存在')
                return render_template('admin/collect_rule_form.html', rule=rule)

        rule.site_name = site_name
        rule.site_identifier = site_identifier
        rule.title_xpath = request.form.get('title_xpath')
        rule.content_xpath = request.form.get('content_xpath')
        rule.request_headers = request.form.get('request_headers')
        
        db.session.commit()
        flash('规则更新成功')
        return redirect(url_for('admin.collect_rules'))
        
    return render_template('admin/collect_rule_form.html', rule=rule)

@bp.route('/collect/rules/delete/<int:id>')
@login_required
@admin_required
def collect_rule_delete(id):
    rule = CollectionRule.query.get_or_404(id)
    db.session.delete(rule)
    db.session.commit()
    flash('规则删除成功')
    return redirect(url_for('admin.collect_rules'))

import threading
import uuid
import time
from flask import jsonify
from bs4 import BeautifulSoup
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from .crawler import BaiduCrawler, XinhuaCrawler
from .models import CollectedItem

collect_jobs = {}

@bp.route('/collect')
@login_required
@admin_required
def collect_index():
    return render_template('admin/collect.html')

@bp.route('/collect/start', methods=['POST'])
@login_required
@admin_required
def collect_start():
    keyword = request.form.get('keyword') or ''
    try:
        count = int(request.form.get('count', '20'))
    except ValueError:
        count = 20
    source = request.form.get('source', 'all')
    
    job_id = str(uuid.uuid4())
    collect_jobs[job_id] = {
        'keyword': keyword,
        'count': count,
        'source': source,
        'progress': 0,
        'message': '准备开始',
        'done': False,
        'results': []
    }

    def run_job(job_id_local):
        job = collect_jobs[job_id_local]
        kw = job['keyword']
        limit = job['count']
        src = job['source']
        
        crawler = BaiduCrawler()
        xinhua = XinhuaCrawler()
        session = requests.Session()
        retry = Retry(total=3, backoff_factor=0.6, status_forcelist=[429, 500, 502, 503, 504], allowed_methods=["GET"])
        adapter = HTTPAdapter(max_retries=retry)
        session.mount('http://', adapter)
        session.mount('https://', adapter)
        
        results = []
        
        try:
            # 1. Xinhua (If All or Xinhua)
            if src in ['all', 'xinhua']:
                try:
                    xi_items = xinhua.fetch_news(kw, max_count=limit)
                    if xi_items:
                        results.extend(xi_items)
                        job['message'] = f'新华网: {len(xi_items)}条'
                except Exception as e:
                    print(f"Xinhua Error: {e}")

            # 2. Bing (If All or Bing)
            if src in ['all', 'bing']:
                try:
                    bi_items = xinhua.fetch_bing_news(kw, max_count=limit)
                    if bi_items:
                        results.extend(bi_items)
                        msg = job['message']
                        job['message'] = f'{msg}; Bing: {len(bi_items)}条' if msg != '准备开始' else f'Bing: {len(bi_items)}条'
                except Exception as e:
                    print(f"Bing Error: {e}")
            
            # 3. Baidu (If All or Baidu)
            if src in ['all', 'baidu']:
                max_pages = (limit // 10) + 2
                if max_pages > 10: max_pages = 10
                page_progress_step = int(100 / max_pages) if max_pages > 0 else 100
                
                page = 0
                while len(results) < limit and page < max_pages:
                    page_param = page * 10
                    params = {
                        'rtt': '1', 'bsst': '1', 'cl': '2', 'tn': 'news',
                        'rsv_dl': 'ns_pc', 'word': kw, 'pn': str(page_param)
                    }
                    headers = crawler.make_headers()
                    headers['Connection'] = 'close'
                    
                    try:
                        resp = session.get(crawler.base_url, params=params, headers=headers, timeout=10, allow_redirects=False)
                        new_items = []
                        
                        if resp.status_code == 302:
                            loc = resp.headers.get('Location', '')
                            if 'wappass.baidu.com' in (resp.url or '') or 'wappass.baidu.com' in loc:
                                job['message'] += ' (百度验证码)'
                            else:
                                try:
                                    follow = session.get(loc or resp.url, headers=headers, timeout=10, allow_redirects=True)
                                    if follow.status_code == 200:
                                        new_items = crawler.parse_html(follow.text)
                                except:
                                    pass
                        elif resp.status_code == 200:
                             new_items = crawler.parse_html(resp.text)
                        
                        if new_items:
                            results.extend(new_items)
                            job['message'] = f'已采集 {len(results)} 条'
                        else:
                            if not results and src == 'baidu':
                                job['message'] = '百度暂无数据'
                            # Don't break immediately if "All", might have other results
                            if src == 'baidu':
                                break
                            
                    except Exception as e:
                        job['message'] = f'异常: {e}'
                        break
                    
                    job['progress'] = min(100, (page + 1) * page_progress_step)
                    page += 1
                    time.sleep(1)
        
        except Exception as e:
            job['message'] = f'运行出错: {e}'
        
        finally:
            # Post-process
            seen_urls = set()
            unique_results = []
            for it in results:
                url = it.get('original_url')
                if url and url not in seen_urls:
                    seen_urls.add(url)
                    it['deep_collected'] = False
                    it['deep_content'] = ''
                    unique_results.append(it)
            
            results = unique_results
            
            if len(results) > limit:
                results = results[:limit]
                
            job['results'] = results
            job['done'] = True
            job['progress'] = 100
            
    threading.Thread(target=run_job, args=(job_id,), daemon=True).start()
    return jsonify({'job_id': job_id})

@bp.route('/collect/status/<job_id>')
@login_required
@admin_required
def collect_status(job_id):
    job = collect_jobs.get(job_id)
    if not job:
        return jsonify({'error': 'not_found'}), 404
    return jsonify({'progress': job['progress'], 'message': job['message'], 'done': job['done']})

@bp.route('/collect/results/<job_id>')
@login_required
@admin_required
def collect_results(job_id):
    job = collect_jobs.get(job_id)
    if not job:
        return jsonify({'error': 'not_found'}), 404
    return jsonify({'results': job['results']})

@bp.route('/collect/deep', methods=['POST'])
@login_required
@admin_required
def collect_deep():
    job_id = request.form.get('job_id')
    index = int(request.form.get('index', '0'))
    job = collect_jobs.get(job_id)
    if not job:
        return jsonify({'error': 'not_found'}), 404
    try:
        item = job['results'][index]
        url = item.get('original_url')
        if not url:
            return jsonify({'error': 'no_url'}), 400
        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
        }
        r = requests.get(url, headers=headers, timeout=15)
        r.encoding = r.apparent_encoding or 'utf-8'
        text = ''
        if r.status_code == 200:
            # Use smart_extract
            _, content = smart_extract(r.text)
            text = content if content else "内容提取失败"
            
        item['deep_collected'] = True
        item['deep_content'] = text
        return jsonify({'ok': True, 'deep_len': len(text)})
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@bp.route('/collect/save', methods=['POST'])
@login_required
@admin_required
def collect_save():
    job_id = request.form.get('job_id')
    indices = request.form.getlist('indices[]') or []
    job = collect_jobs.get(job_id)
    if not job:
        return jsonify({'error': 'not_found'}), 404
    saved = 0
    for idx_str in indices:
        try:
            idx = int(idx_str)
            item = job['results'][idx]
            db_item = CollectedItem(
                keyword=job['keyword'],
                title=item.get('title'),
                summary=item.get('summary'),
                source=item.get('source'),
                cover_url=item.get('cover'),
                original_url=item.get('original_url'),
                deep_collected=item.get('deep_collected', False),
                deep_content=item.get('deep_content') or '',
                stored=True,
                user_id=current_user.id
            )
            db.session.add(db_item)
            db.session.flush() # Ensure ID is generated

            # Save to NewPolicy if deep collected
            if db_item.deep_collected and db_item.deep_content:
                policy = NewPolicy(
                    collected_item_id=db_item.id,
                    title=db_item.title,
                    content=db_item.deep_content
                )
                db.session.add(policy)

            saved += 1
        except Exception:
            continue
    db.session.commit()
    return jsonify({'ok': True, 'saved': saved})

@bp.route('/collect/save_one', methods=['POST'])
@login_required
@admin_required
def collect_save_one():
    job_id = request.form.get('job_id')
    index_raw = request.form.get('index')
    if not job_id or index_raw is None:
        return jsonify({'ok': False, 'error': 'bad_request'})
    try:
        index = int(index_raw)
    except Exception:
        return jsonify({'ok': False, 'error': 'index_invalid'})

    job = collect_jobs.get(job_id)
    if not job or 'results' not in job:
        return jsonify({'ok': False, 'error': 'job_not_found'})
    results = job.get('results') or []
    if not (0 <= index < len(results)):
        return jsonify({'ok': False, 'error': 'index_out_of_range'})
    item = results[index]

    db_item = CollectedItem(
        keyword=job.get('keyword', ''),
        title=item.get('title') or '',
        summary=item.get('summary') or '',
        source=item.get('source') or '',
        cover_url=item.get('cover') or '',
        original_url=item.get('original_url') or '',
        deep_collected=item.get('deep_collected', False),
        deep_content=item.get('deep_content') or '',
        stored=True,
        user_id=current_user.id
    )
    db.session.add(db_item)
    db.session.flush()

    if db_item.deep_collected and db_item.deep_content:
        policy = NewPolicy(
            collected_item_id=db_item.id,
            title=db_item.title,
            content=db_item.deep_content
        )
        db.session.add(policy)

    db.session.commit()
    item['stored'] = True
    return jsonify({'ok': True})

@bp.route('/repository')
@login_required
@admin_required
def repository_index():
    q = request.args.get('q', '').strip()
    query = CollectedItem.query
    if q:
        query = query.filter((CollectedItem.title.contains(q)) | (CollectedItem.keyword.contains(q)))
    items = query.order_by(CollectedItem.id.desc()).limit(200).all()
    return render_template('admin/repository.html', items=items, q=q)

@bp.route('/repository/edit/<int:id>', methods=['GET', 'POST'])
@login_required
@admin_required
def repository_edit(id):
    item = CollectedItem.query.get_or_404(id)
    if request.method == 'POST':
        item.keyword = request.form.get('keyword') or item.keyword
        item.title = request.form.get('title') or item.title
        item.summary = request.form.get('summary') or item.summary
        item.source = request.form.get('source') or item.source
        item.cover_url = request.form.get('cover_url') or item.cover_url
        item.original_url = request.form.get('original_url') or item.original_url
        item.deep_content = request.form.get('deep_content') or item.deep_content
        item.deep_collected = bool(request.form.get('deep_collected'))
        item.stored = bool(request.form.get('stored'))
        db.session.commit()
        flash('数据已更新')
        return redirect(url_for('admin.repository_index'))
    return render_template('admin/repository_edit.html', item=item)

@bp.route('/repository/delete/<int:id>', methods=['POST'])
@login_required
@admin_required
def repository_delete(id):
    item = CollectedItem.query.get_or_404(id)
    db.session.delete(item)
    db.session.commit()
    return jsonify({'ok': True})

@bp.route('/repository/analyze/<int:id>', methods=['POST'])
@login_required
@admin_required
def repository_analyze(id):
    # 预留接口：后期接入AI解析
    return jsonify({'ok': False, 'message': 'AI解析功能待实现'})

def smart_extract(html_content):
    try:
        tree = lhtml.fromstring(html_content)
        
        # 1. Title Extraction
        title = ""
        # Try h1
        h1s = tree.xpath('//h1')
        if h1s:
            title = h1s[0].text_content().strip()
        # Try title tag
        if not title:
            titles = tree.xpath('//title')
            if titles:
                title = titles[0].text_content().strip()
        
        # 2. Content Extraction (Heuristic: All P tags with enough length)
        ps = tree.xpath('//p')
        content_parts = []
        for p in ps:
            txt = p.text_content().strip()
            # Filter out short nav/footer links
            if len(txt) > 10: 
                content_parts.append(txt)
        
        content = "\n\n".join(content_parts)
        
        # Fallback: if p tags failed, try body text (noisy but better than nothing)
        if not content:
            # Remove scripts and styles first
            for bad in tree.xpath('//script | //style | //noscript'):
                bad.getparent().remove(bad)
            content = tree.text_content().strip()
            # Simple cleanup
            lines = [line.strip() for line in content.splitlines() if len(line.strip()) > 20]
            content = "\n".join(lines)
            
        return title, content
    except Exception:
        return "", ""

@bp.route('/repository/deep_collect', methods=['POST'])
@login_required
@admin_required
def repository_deep_collect():
    data = request.get_json()
    if not data or 'ids' not in data:
        return jsonify({'code': 1, 'message': 'Invalid parameters'})
    
    ids = data['ids']
    success_count = 0
    failed_count = 0
    errors = []
    
    for item_id in ids:
        item = CollectedItem.query.get(item_id)
        if not item:
            failed_count += 1
            continue
            
        # Match rule by site_name == item.source
        # If no source, we can still try generic extraction
        
        rule = None
        if item.source:
            rule = CollectionRule.query.filter_by(site_name=item.source).first()
        
        # Try fallback rule if specific rule missing
        if not rule:
             rule = CollectionRule.query.filter_by(site_name='通用规则').first()
            
        try:
            headers = {}
            if rule and rule.request_headers:
                try:
                    headers = json.loads(rule.request_headers)
                except:
                    pass
            
            # Ensure User-Agent
            if 'User-Agent' not in headers:
                 headers['User-Agent'] = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'

            # Request
            resp = requests.get(item.original_url, headers=headers, timeout=15)
            resp.encoding = resp.apparent_encoding or 'utf-8'
            
            # Auto update cookies if Set-Cookie is present (Only if we have a rule to update)
            if rule and resp.cookies:
                cookie_dict = resp.cookies.get_dict()
                if cookie_dict:
                    current_cookie_str = headers.get('Cookie', '')
                    current_cookies = {}
                    if current_cookie_str:
                        for c in current_cookie_str.split(';'):
                            if '=' in c:
                                parts = c.strip().split('=', 1)
                                if len(parts) == 2:
                                    current_cookies[parts[0].strip()] = parts[1].strip()
                    
                    current_cookies.update(cookie_dict)
                    new_cookie_str = '; '.join([f"{k}={v}" for k, v in current_cookies.items()])
                    
                    # Update rule only if changed
                    if new_cookie_str != headers.get('Cookie'):
                        headers['Cookie'] = new_cookie_str
                        rule.request_headers = json.dumps(headers, ensure_ascii=False, indent=2)
                        rule.updated_at = datetime.utcnow()
                        db.session.add(rule)
            
            if resp.status_code == 200:
                tree = lhtml.fromstring(resp.text)
                
                extracted_title = ""
                extracted_content = ""
                has_content = False
                
                # Method A: Rule-based
                if rule and (rule.title_xpath or rule.content_xpath):
                    # Parse Title
                    if rule.title_xpath:
                        titles = tree.xpath(rule.title_xpath)
                        if titles:
                            t = titles[0]
                            if hasattr(t, 'text_content'):
                                extracted_title = t.text_content().strip()
                            else:
                                extracted_title = str(t).strip()
                    
                    # Parse Content
                    if rule.content_xpath:
                        contents = tree.xpath(rule.content_xpath)
                        if contents:
                            full_content = ""
                            for c in contents:
                                if hasattr(c, 'text_content'):
                                    full_content += c.text_content().strip() + "\n"
                                elif hasattr(c, 'get'):
                                    full_content += lhtml.tostring(c, encoding='unicode', method='html')
                                else:
                                    full_content += str(c).strip() + "\n"
                            extracted_content = full_content
                            has_content = True
                
                # Method B: Smart Fallback (if Rule failed or no rule)
                if not has_content:
                     t, c = smart_extract(resp.text)
                     if c:
                         extracted_content = c
                         has_content = True
                         if not extracted_title and t:
                             extracted_title = t

                if has_content:
                    if extracted_title:
                        item.title = extracted_title
                    item.deep_content = extracted_content
                    item.deep_collected = True
                    
                    success_count += 1
                    # Save to NewPolicy
                    policy = NewPolicy.query.filter_by(collected_item_id=item.id).first()
                    if not policy:
                        policy = NewPolicy(collected_item_id=item.id)
                    policy.title = item.title
                    policy.content = item.deep_content
                    db.session.add(policy)
                else:
                    failed_count += 1
                    errors.append(f"ID {item_id}: 内容提取失败 (规则与智能提取均无效)")
            else:
                failed_count += 1
                errors.append(f"ID {item_id}: 请求失败 status={resp.status_code}")

        except Exception as e:
            failed_count += 1
            errors.append(f"ID {item_id}: 异常 {str(e)}")
            
    db.session.commit()
    return jsonify({
        'code': 0, 
        'success': success_count, 
        'failed': failed_count, 
        'errors': errors
    })

@bp.route('/repository/preview/<int:id>')
@login_required
@admin_required
def repository_preview(id):
    item = CollectedItem.query.get_or_404(id)
    policy = item.policy
    return render_template('admin/repository_preview.html', item=item, policy=policy)

# AI Engine Management
@bp.route('/ai_engine')
@login_required
@admin_required
def ai_engine_index():
    engines = AIEngine.query.order_by(AIEngine.updated_at.desc()).all()
    return render_template('admin/ai_engine_index.html', engines=engines)

@bp.route('/ai_engine/add', methods=['GET', 'POST'])
@login_required
@admin_required
def ai_engine_add():
    if request.method == 'POST':
        provider = request.form.get('provider')
        api_url = request.form.get('api_url')
        api_key = request.form.get('api_key')
        model_name = request.form.get('model_name')
        
        engine = AIEngine(
            provider=provider,
            api_url=api_url,
            api_key=api_key,
            model_name=model_name
        )
        db.session.add(engine)
        db.session.commit()
        flash('AI引擎添加成功')
        return redirect(url_for('admin.ai_engine_index'))
    return render_template('admin/ai_engine_form.html', engine=None)

@bp.route('/ai_engine/edit/<int:id>', methods=['GET', 'POST'])
@login_required
@admin_required
def ai_engine_edit(id):
    engine = AIEngine.query.get_or_404(id)
    if request.method == 'POST':
        engine.provider = request.form.get('provider')
        engine.api_url = request.form.get('api_url')
        engine.api_key = request.form.get('api_key')
        engine.model_name = request.form.get('model_name')
        db.session.commit()
        flash('AI引擎更新成功')
        return redirect(url_for('admin.ai_engine_index'))
    return render_template('admin/ai_engine_form.html', engine=engine)

@bp.route('/ai_engine/delete/<int:id>', methods=['POST'])
@login_required
@admin_required
def ai_engine_delete(id):
    engine = AIEngine.query.get_or_404(id)
    db.session.delete(engine)
    db.session.commit()
    flash('AI引擎删除成功')
    return redirect(url_for('admin.ai_engine_index'))

@bp.route('/ai_engine/chat/<int:id>')
@login_required
@admin_required
def ai_engine_chat(id):
    engine = AIEngine.query.get_or_404(id)
    return render_template('admin/ai_engine_chat.html', engine=engine)

@bp.route('/ai_engine/chat_api', methods=['POST'])
@login_required
@admin_required
def ai_engine_chat_api():
    engine_id = request.form.get('engine_id')
    message = request.form.get('message')
    
    if not engine_id or not message:
        return jsonify({'ok': False, 'error': 'Missing parameters'})
        
    engine = AIEngine.query.get(engine_id)
    if not engine:
        return jsonify({'ok': False, 'error': 'Engine not found'})
        
    try:
        headers = {
            "Authorization": f"Bearer {engine.api_key}",
            "Content-Type": "application/json"
        }
        
        # OpenAI-compatible payload
        payload = {
            "model": engine.model_name,
            "messages": [
                {"role": "user", "content": message}
            ],
            "temperature": 0.7
        }
        
        # Using stream=False for simplicity in this test feature
        api_url = engine.api_url.rstrip('/')
        resp = requests.post(api_url, json=payload, headers=headers, timeout=30)
        
        # Auto-fix: if 404 and URL doesn't look like a chat endpoint, try appending /chat/completions
        if resp.status_code == 404 and 'chat/completions' not in api_url:
            retry_url = f"{api_url}/chat/completions"
            resp = requests.post(retry_url, json=payload, headers=headers, timeout=30)

        if resp.status_code == 200:
            data = resp.json()
            # Try to parse standard OpenAI response
            try:
                reply = data['choices'][0]['message']['content']
                return jsonify({'ok': True, 'reply': reply})
            except (KeyError, IndexError):
                return jsonify({'ok': False, 'error': f'Unexpected response format: {resp.text[:200]}'})
        else:
            return jsonify({'ok': False, 'error': f'API Error {resp.status_code} ({resp.url}): {resp.text[:200]}'})
            
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)})
