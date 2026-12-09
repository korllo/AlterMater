"""Exercise the buyer and merchant OTA controls in an isolated Chrome with simulated devices."""
import html
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


WEB = Path(__file__).resolve().parents[1] / "backend/web"
CHROME = (os.environ.get("CHROME_BIN") or shutil.which("google-chrome") or shutil.which("chromium")
          or str(Path(os.environ.get("ProgramFiles", "")) / "Google/Chrome/Application/chrome.exe"))

FIXTURE = """
const A='02:11:22:33:44:55',B='02:11:22:33:44:66', posts=[], dialogs=[];
const devices=[{mac:A,name:'Desk A',fw:'tfx1-0.4.1',account_id:2},{mac:B,name:'Desk B',fw:'tfx1-0.4.0'}];
const states=new Map(devices.map(d=>[d.mac,{current:d.fw,latest:'tfx1-0.4.2',status:'available',can_update:true}]));
let allow=false, holdA=false, unblockA, connected=true;
window.confirm=msg=>{dialogs.push(msg);return allow};
window.fetch=async(path,opts={})=>{
 const u=new URL(path,'http://fixture.invalid'),mac=u.searchParams.get('mac');
 let body;
 switch(u.pathname){
 case '/api/v1/auth/me': body={authed:true,is_admin:true,account:{role,email:'test@example.invalid'},merchant_views:['devices']};break;
 case '/api/v1/portal/me':body={name:'Tester',devices};break;
 case '/api/v1/mch/devices':body={items:devices,total:2,page:1,size:12};break;
 case '/api/v1/admin/state':body={device:devices.find(d=>d.mac===mac),device_online:connected,locale:'zh-CN',
   pages:{current:'clock'},faces:[],settings:{},location:{},server_time:1800000000};break;
 case '/api/v1/i18n':body={web:{},device:{}};break;
 case '/api/v1/admin/firmware':
   if(!states.has(mac))throw Error('Missing target MAC');
   if(opts.method==='POST'){
     posts.push([mac,opts.body]);
     await new Promise(r=>setTimeout(r,90));
     Object.assign(states.get(mac),{status:'queued',can_update:false});
   }
   body={ok:true,firmware:{...states.get(mac)}};
   if(holdA && mac===A){holdA=false;await new Promise(r=>{unblockA=r})}
   break;
 default:throw Error('Unexpected request '+u.pathname);
 }
 return new Response(JSON.stringify(body),{headers:{'Content-Type':'application/json'}});
};
"""

INTERACTIONS = """
document.addEventListener('DOMContentLoaded',async()=>{
 const el=s=>document.querySelector(s),fw=k=>el('[data-fw="'+k+'"]'),button=m=>el('[data-firmware="'+m+'"]');
 const sleep=ms=>new Promise(r=>setTimeout(r,ms));
 async function until(test,msg){for(let i=0;i<70;i++){if(test())return;await sleep(50)}throw Error(msg)}
 function check(ok,msg){if(!ok)throw Error(msg)}
 function set(status,more={}){Object.assign(states.get(B),{status,can_update:false,progress:null,message:''},more)}
 try {
  if(pane==='admin'){
    await until(()=>el('#devQ'),'merchant list');
    if(role==='support'){
      check(!button(A)&&!button(B),'support controls must be absent');done();return;
    }
    holdA=true;button(A).click();await until(()=>unblockA,'pending first device');
    el('#drawer [data-close]').click();check(document.activeElement===button(A),'opener focus');
    button(B).click();
    await until(()=>fw('latest')?.textContent==='v0.4.2','B version');
    unblockA();await sleep(60);check(el('#drawer .drawer-head').textContent.includes(B),'drawer identity');
  }
  await until(()=>fw('update')&&!fw('update').hidden,'available action');
  check(fw('current').textContent==='v0.4.0'&&fw('latest').textContent==='v0.4.2','selected device versions');
  check(!fw('notice').hidden && fw('notice').textContent.includes('restart'),'visible reboot notice');
  check(fw('update').getBoundingClientRect().right<=innerWidth,'action within viewport');
  fw('update').click();check(!posts.length&&dialogs[0].includes(B),'cancel targeted confirmation');
  allow=true;fw('update').click();fw('update').click();
  await until(()=>fw('status').textContent.includes('Waiting for the device'),'queued');
  check(posts.length===1&&posts[0][0]===B&&posts[0][1]==='{}','only one targeted POST');
  set('installing',{delivery_confirmed:false});fw('refresh').click();
  await until(()=>fw('status').textContent==='Waiting for the device to confirm receipt','offered update waits for device receipt');
  set('installing',{progress:42,delivery_confirmed:true});await until(()=>fw('progress').value===42,'polled progress');
  check(!fw('progress').hidden && fw('update').hidden,'installation cannot be repeated');
  set('failed',{can_update:true,message:'下载中断或超时'});
  await until(()=>fw('update').textContent==='Retry update','polling failed result');
  check(fw('message').textContent==='The download was interrupted or timed out.'&&posts.length===1,'failure requires manual retry');
  fw('update').click();await until(()=>posts.length===2&&fw('status').textContent.includes('Waiting for the device'),'user retries');
  set('succeeded',{current:'tfx1-0.4.2'});await until(()=>fw('current').textContent==='v0.4.2','completion');
  for(const status of ['offline','up_to_date','unsupported']){
    set(status);fw('refresh').click();await until(()=>!fw('refresh').disabled,'refresh');
    check(fw('update').hidden&&posts.length===2,status+' read only');
  }
  if(pane==='portal'){
    connected=false;
    await until(()=>el('#overviewConnection').textContent==='Offline','overview reconnect state');
    check(el('#overviewBadge').textContent==='Offline' && el('#devText').textContent==='Device offline','consistent status badges');
  }
  done();
 }catch(e){el('#outcome').textContent='FAIL '+e.stack}
 function done(){el('#outcome').textContent='PASS'}
});
"""


class FirmwareWebTest(unittest.TestCase):
    @unittest.skipUnless(Path(CHROME).is_file(), "set CHROME_BIN to run the isolated browser")
    def test_pages(self):
        for pane, role, width in [('portal', 'buyer', 390), ('portal', 'buyer', 1200),
                                  ('admin', 'owner', 390), ('admin', 'owner', 1200),
                                  ('admin', 'support', 390)]:
            with self.subTest(pane=pane, role=role, width=width), tempfile.TemporaryDirectory() as tmp:
                page = (WEB / pane / 'index.html').read_text(encoding='utf8')
                def local_asset(match):
                    prefix, path = match.groups()
                    file = WEB / path.lstrip('/') if path.startswith('/') else WEB / pane / path
                    return prefix + file.as_uri() + '"'
                page = re.sub(r'((?:src|href)=")([^"]+\.(?:css|js))(?:\?[^"]*)?"', local_asset, page)
                page = page.replace('<head>', f"<head><script>const pane='{pane}',role='{role}';{FIXTURE}</script>")
                page = page.replace('</body>', '<output id="outcome"></output><script>' + INTERACTIONS + '</script></body>')
                path = Path(tmp) / 'fixture.html'
                path.write_text(page, encoding='utf8')
                target = path.as_uri() + ('?mac=02:11:22:33:44:66#device' if pane == 'portal' else '#devices')
                cmd = [CHROME, '--headless=new', '--no-first-run', '--disable-background-networking', '--disable-gpu',
                       '--user-data-dir=' + str(Path(tmp) / 'profile'), f'--window-size={width},920',
                       '--virtual-time-budget=25000', '--dump-dom', target]
                result = subprocess.run(cmd, capture_output=True, encoding='utf8', errors='replace', timeout=45)
                match = re.search(r'<output id="outcome">(.*?)</output>', result.stdout, re.S)
                self.assertIsNotNone(match, result.stderr[-600:])
                self.assertEqual(html.unescape(match[1]), 'PASS')


if __name__ == '__main__':
    unittest.main()
