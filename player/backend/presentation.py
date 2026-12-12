"""English interface labels. Never translate or modify stored comic scripts/images."""
import copy
import re

LABELS = {
    '雨停之前': 'Before the Rain Stops',
    '前任，请看清': 'Look Again, Ex',
    '这份功劳，归我': 'Credit Where It’s Due',
    '这口锅，我不背': 'Not My Mess',
    '这一次，别回头': 'Never Look Back',
    '尹知夏': 'Zhixia Yin', '约书亚': 'Joshua', '主角': 'You',
    '林夏': 'Xia Lin', '周衡': 'Heng Zhou',
    '当面问清楚': 'Confront him', '拨通她的电话': 'Call her',
    '把这一夜写成故事': 'Turn this night into a story',
    '先把自己的生活安顿好': 'Put my own life first',
    '让他公开说清事实': 'Ask him to tell the truth publicly',
    '拒绝镜头，私下告别': 'Say goodbye away from the cameras',
    '邀请道允陪我走一段': 'Ask Doyun to walk with me',
    '今晚，我想独自回家': 'Go home on my own tonight',
    '换个结局': 'Try Another Ending', '重新开始': 'Start Again',
    '从头再爽一次': 'Read Again', '换一个选择': 'Make Another Choice',
    '返回上一页': 'Back One Page', '返回上一步': 'Go Back',
    '继续这个故事': 'Continue the Story',
    '亮出我的新身份': 'Reveal who I am now', '直接走向主舞台': 'Walk straight to the stage',
    '把过去说清楚': 'Set the record straight', '用作品回应': 'Let my work speak',
    '留下最后一句话': 'Have the last word', '转身迎接新生活': 'Start my next chapter',
    '听完他的道歉': 'Hear his apology', '把高光留给自己': 'Keep the spotlight',
    '亮出原始记录': 'Show the original records', '直接现场演示': 'Give a live demonstration',
    '逐项确认贡献': 'Confirm each contribution', '回答最关键的问题': 'Answer the key question',
    '要求书面确认署名': 'Get the credit in writing', '争取直接负责项目': 'Take the lead on the project',
    '让成果正式署名': 'Put my name on the work', '站上下一次主讲台': 'Lead the next presentation',
    '展示完整时间线': 'Show the full timeline', '当面核对分工': 'Review the responsibilities together',
    '补全被截断的证据': 'Show the missing evidence', '对照实际交付结果': 'Compare the actual deliverables',
    '明确我的责任边界': 'Make my boundaries clear', '推动变更确认规则': 'Set a clear change process',
    '要求正式更正': 'Ask for an official correction', '用交付赢得认可': 'Let the results earn recognition',
    '欢迎来到你的主场': 'Welcome to your story', '领取本地体验积分': 'Local demo credits claimed',
    '未完成页面 · 体验积分退回': 'Unfinished pages · Credits refunded',
    '管理员分配体验额度': 'Beta credits from the site owner',
    '复仇主题界面测试（自动清理）': 'Revenge UI test (automatically removed)',
}


def label(value):
    return LABELS.get(value, value)


def title(value):
    if value in LABELS:return LABELS[value]
    value=value.replace(' · 我的版本',' · My edition')
    for original in ('雨停之前','前任，请看清','这份功劳，归我','这口锅，我不背','这一次，别回头'):
        if value.startswith(original):return LABELS[original]+value[len(original):]
    return value


def graph(value):
    result=copy.deepcopy(value)
    if result:
        for node in result['nodes'].values():
            for entry in node.get('choices',[])+node.get('replay',[]):entry['text']=label(entry['text'])
    return result


def ledger_label(value):
    match=re.fullmatch(r'绘制《(.*)》· (\d+) 页',value)
    if match:
        count=int(match[2]);return f'Illustrate “{title(match[1])}” · {count} '+('page' if count==1 else 'pages')
    return label(value)


def job_error(value, code=None):
    if code in {'provider_auth','provider_configuration'}:
        return 'The image service is not ready. Contact the site owner. Your photos and completed pages are saved.'
    if not value or not re.search(r'[\u4e00-\u9fff]',value):return value
    return {
        'provider_auth':'The model service could not authenticate. Check the API key or sign in again. Your work is saved.',
        'provider_quota':'The model service is out of credit or busy. Check your provider account and try again later.',
        'provider_timeout':'The model service timed out. Completed pages are saved; unfinished pages are refunded.',
        'provider_connect_timeout':'The connection timed out. Check your network or proxy and try again.',
        'provider_configuration':'The model service does not support these settings. Check the model and API base URL.',
        'reference_image_error':'A reference photo could not be read. Upload it again before retrying.',
    }.get(code,'This task could not finish. Your saved pages are still available. Please try again.')
