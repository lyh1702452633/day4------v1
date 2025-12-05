from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import datetime
from . import db

class Role(db.Model):
    __tablename__ = 'roles'
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(64), unique=True)
    description = db.Column(db.String(255))
    
    # 预定义角�? 'admin', 'user'
    
    def __repr__(self):
        return f'<Role {self.name}>'

class User(UserMixin, db.Model):
    __tablename__ = 'users'
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(64), unique=True, nullable=False)
    password_hash = db.Column(db.String(128))
    role_id = db.Column(db.Integer, db.ForeignKey('roles.id'))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    role = db.relationship('Role', backref='users')

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)
        
    @property
    def is_admin(self):
        return self.role and self.role.name == 'admin'

class SystemSetting(db.Model):
    __tablename__ = 'system_settings'
    key = db.Column(db.String(64), primary_key=True)
    value = db.Column(db.Text)


class CollectedItem(db.Model):
    __tablename__ = 'collected_items'
    id = db.Column(db.Integer, primary_key=True)
    keyword = db.Column(db.String(128))
    title = db.Column(db.String(512))
    summary = db.Column(db.Text)
    source = db.Column(db.String(128))
    cover_url = db.Column(db.Text)
    original_url = db.Column(db.Text)
    deep_collected = db.Column(db.Boolean, default=False)
    deep_content = db.Column(db.Text)
    stored = db.Column(db.Boolean, default=False)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    user = db.relationship('User', backref='collected_items')

    def __repr__(self):
        return f"<CollectedItem {self.title[:20] if self.title else ''}>"

class CollectionRule(db.Model):
    __tablename__ = 'collection_rules'
    id = db.Column(db.Integer, primary_key=True)
    site_name = db.Column(db.String(128))
    site_identifier = db.Column(db.String(128), unique=True, nullable=False)
    title_xpath = db.Column(db.String(512))
    content_xpath = db.Column(db.String(512))
    request_headers = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    def __repr__(self):
        return f'<CollectionRule {self.site_identifier}>'

class NewPolicy(db.Model):
    __tablename__ = 'new_policies'
    id = db.Column(db.Integer, primary_key=True)
    collected_item_id = db.Column(db.Integer, db.ForeignKey('collected_items.id'), unique=True)
    title = db.Column(db.String(512))
    content = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    collected_item = db.relationship('CollectedItem', backref=db.backref('policy', uselist=False))

class AIEngine(db.Model):
    __tablename__ = 'ai_engines'
    id = db.Column(db.Integer, primary_key=True)
    provider = db.Column(db.String(128))  # 服务商名称
    api_url = db.Column(db.String(512))   # API URL
    api_key = db.Column(db.String(512))   # API Key
    model_name = db.Column(db.String(128)) # 模型名称
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    def __repr__(self):
        return f'<AIEngine {self.model_name}>'
