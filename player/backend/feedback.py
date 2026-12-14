"""Private authenticated feedback inbox, separate from public rights reports."""
from contextlib import contextmanager
from datetime import datetime, timezone
import re
import time

from flask import abort, jsonify, redirect, render_template, request
import auth
from tenancy import hosted

CATEGORIES = {'suggestion':'建议','comic':'漫画或生成','account':'登录或账户',
              'billing':'购买或积分','other':'其他'}
IDENTIFIER = re.compile(r'[0-9a-f]{32}')
REQUEST_ID = re.compile(r'[0-9a-f-]{16,64}')
PAGE_SIZE = 30


@contextmanager
def database():
    # Use the account database so an actual account deletion cascades to
    # its feedback. No copy of the account email is stored in the inbox.
    with auth.database() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS account_feedback (
            id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            category TEXT NOT NULL, details TEXT NOT NULL, request_id TEXT NOT NULL,
            created INTEGER NOT NULL, reviewed INTEGER, UNIQUE(user_id,request_id)
        )""")
        db.execute('CREATE INDEX IF NOT EXISTS account_feedback_created ON account_feedback(created)')
        db.execute('CREATE INDEX IF NOT EXISTS account_feedback_user_date ON account_feedback(user_id,created)')
        yield db


def submit():
    if not hosted():abort(404)
    user=auth.current_user()
    if not user:abort(401)
    body=request.get_json(silent=True)
    if not isinstance(body,dict) or set(body)!={'category','details','requestId'}:
        raise ValueError('Choose a topic and enter your feedback.')
    category,details,request_id=body['category'],body['details'],body['requestId']
    if type(category) is not str or category not in CATEGORIES:
        raise ValueError('Choose a feedback topic.')
    if type(details) is not str or not 5<=len(details.strip())<=1500 or '\x00' in details:
        raise ValueError('Enter feedback of 5–1,500 characters.')
    if type(request_id) is not str or not REQUEST_ID.fullmatch(request_id):
        raise ValueError('Refresh the form and try again.')
    details=details.strip()
    timestamp=int(time.time())
    uid=user['id']
    with database() as db:
        db.execute('BEGIN IMMEDIATE')
        existing=db.execute('SELECT category,details FROM account_feedback WHERE user_id=? AND request_id=?',
                            (uid,request_id)).fetchone()
        if existing is not None:
            if (existing['category'],existing['details'])!=(category,details):
                abort(409,description='This feedback attempt was already used. Reopen the form and try again.')
            return jsonify(received=True)
        last,n=db.execute('SELECT MAX(created),COUNT(*) FROM account_feedback WHERE user_id=? AND created>?',
                          (uid,timestamp-86400)).fetchone()
        if n>=5 or (last is not None and timestamp-last<60):
            abort(429,description='Please wait before sending more feedback.')
        if db.execute('SELECT COUNT(*) FROM account_feedback WHERE created>?',(timestamp-86400,)).fetchone()[0]>=100:
            abort(429,description='Feedback is temporarily busy. Please try again later.')
        import uuid
        db.execute('INSERT INTO account_feedback VALUES (?,?,?,?,?,?,NULL)',
                   (uuid.uuid4().hex,uid,category,details,request_id,timestamp))
    return jsonify(received=True),201


def admin_inbox():
    status=request.args.get('status','pending')
    if status not in {'pending','reviewed'}:abort(400)
    page=request.args.get('page',1,type=int)
    if not 1<=page<=10000:abort(404)
    predicate='IS NULL' if status=='pending' else 'IS NOT NULL'
    with database() as db:
        total=db.execute('SELECT COUNT(*) FROM account_feedback WHERE reviewed IS NULL').fetchone()[0]
        rows=db.execute(f'''SELECT f.*,u.email FROM account_feedback f JOIN users u ON u.id=f.user_id
                            WHERE f.reviewed {predicate} ORDER BY f.created DESC, f.id DESC LIMIT ? OFFSET ?''',
                        (PAGE_SIZE+1,(page-1)*PAGE_SIZE)).fetchall()
    return render_template('admin_feedback.html',items=rows[:PAGE_SIZE],page=page,more=len(rows)>PAGE_SIZE,
                           status=status,pending=total,labels=CATEGORIES,fmt=_date,csrf=auth.csrf_token())


def _date(stamp):
    return datetime.fromtimestamp(stamp,timezone.utc).strftime('%Y-%m-%d %H:%M UTC')


def mark_reviewed(identity):
    if not IDENTIFIER.fullmatch(identity):abort(404)
    with database() as db:
        if db.execute('UPDATE account_feedback SET reviewed=? WHERE id=? AND reviewed IS NULL',
                      (int(time.time()),identity)).rowcount!=1:abort(404)
    return redirect('/admin/feedback',code=303)


def install(app):
    if not hosted():return
    # Existing account auth + CSRF guards the API. Existing hosted guard
    # protects every /admin route and checks CSRF on the review action.
    app.add_url_rule('/api/feedback','submit_feedback',submit,methods=['POST'])
    app.add_url_rule('/admin/feedback','admin_feedback',admin_inbox,methods=['GET'])
    app.add_url_rule('/admin/feedback/<identity>/review','admin_review_feedback',mark_reviewed,methods=['POST'])
