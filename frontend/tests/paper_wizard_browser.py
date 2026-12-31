"""Chromium component regression using fake transport; never target production."""
import os
import sys
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright, expect
url, mode = sys.argv[1:]
assert urlsplit(url).hostname in ("localhost", "127.0.0.1") and mode in ("native", "camp")
with sync_playwright() as p:
    browser = p.chromium.launch(executable_path=os.environ.get('CHROMIUM_PATH') or None, args=['--no-sandbox'])
    for width in (1366,390):
        page=browser.new_page(viewport={'width':width,'height':844})
        page.goto(url+'/tests/paper-wizard-browser.html')
        upload=page.locator('input[type=file]')
        if mode=='camp':
            expect(upload).to_be_disabled()
            page.get_by_label('Camp class').select_option('9')
        def paper(name, data): return {'name':name,'mimeType':'application/octet-stream','buffer':data}
        upload.set_input_files([paper('first.docx',b'first'),paper('second.pdf',b'second')])
        expect(page.get_by_role('heading',name='2 questions · 1 incomplete')).to_be_visible()
        expect(page.get_by_role('button',name='Exam settings')).to_be_disabled()
        question=page.locator('.pw-item').first
        question.get_by_label('A',exact=True).uncheck()
        question.get_by_label('B',exact=True).check()
        page.locator('.pw-item').nth(1).get_by_label('B',exact=True).check()
        page.get_by_role('button',name='Add papers').click()
        upload.set_input_files([paper('extra.docx',b'good'),paper('broken.pdf',b'bad')])
        expect(page.get_by_role('alert')).to_contain_text('This batch was not added')
        page.get_by_role('button',name='Review 2 questions').click()
        expect(page.get_by_role('heading',name='2 questions · 0 incomplete')).to_be_visible()
        page.get_by_role('button',name='Exam settings').click()
        if mode=='native': page.get_by_label('Candidates · one per line').fill('Synthetic Candidate')
        publish=page.get_by_role('button',name='Publish exam')
        review=page.get_by_label('I checked the paper, answer key and exam settings.')
        expect(publish).to_be_disabled()
        review.check()
        expect(publish).to_be_enabled()
        page.get_by_label('Duration in minutes').fill('35')
        expect(review).not_to_be_checked()
        expect(publish).to_be_disabled()
        review.check()
        publish.click()
        expect(page.get_by_role('alert')).to_contain_text('Connection lost')
        publish.click()
        expect(page.get_by_role('status')).to_contain_text('2 questions')
        calls=page.evaluate('window.paperCalls.filter(c=>c.action==="publish")')
        assert len(calls)==2 and calls[0]==calls[1],calls
        assert calls[0]['questions'][0]['answers']==[1] and calls[0]['questions'][1]['answers']==[1]
        assert calls[0]['minutes']==35
        if mode=='camp': assert calls[0]['group']==9 and calls[0]['candidates']==[]
        else: assert calls[0]['candidates']==['Synthetic Candidate']
        assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth + 1')
        print(f'PASS {mode} {width}px: mixed upload, correction, failed batch recovery, review, same-request retry and payload')
        page.close()
    browser.close()
