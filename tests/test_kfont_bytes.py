#!/usr/bin/env python3
"""Trusted raw byte font spans: guarded RGB24/32 oracle and allocation markers."""
from pathlib import Path
import contextlib,io,json,os,random,shutil,subprocess,sys,tempfile,time
ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT/'tests'))
import qemu_launch as ql
sys.path.insert(0,str(ROOT))
from x64gen import build_x64,build_xkernel
ql.skip_or_fail('kfont bytes')
qemu=ql.binary()
env=dict(os.environ,HSPATH=str(ROOT)+':'+str(ROOT/'kernel')+':'+str(ROOT/'selfhost')+':'+str(ROOT/'selfhost/be'),HSROOT=str(ROOT))
os.environ['HSPATH']=env['HSPATH']
forms={'H':[17,17,17,31,17,17,17],'I':[31,4,4,4,4,4,31],
       'A':[14,17,17,31,17,17,17],'?':[14,17,1,2,4,0,4],' ':[0]*7,'@':[14,17,23,21,23,16,14]}
passed=0
with tempfile.TemporaryDirectory()as temp:
    d=Path(temp);driver=d/'driver'
    if '--python-bootstrap'in sys.argv:
        with contextlib.redirect_stdout(io.StringIO()):rc=build_x64(str(ROOT/'selfhost/be/kernel_ir.holy'),str(driver))
        assert not rc
    else:
        r=subprocess.run([str(ROOT/'bootstrap/hs-hosted-x86_64'),str(ROOT/'selfhost/be/kernel_ir.holy'),str(driver)],env=env,capture_output=True,timeout=240);assert not r.returncode,r.stderr[-250:]
    for bpp,channels in [(3,[0,1,2]),(4,[2,1,0])]:
        w,h=43,29;pitch=w*bpp+7;size=pitch*h+32;want=[90]*size
        lines=['import kfont','def address(text):','  unsafe:','    return as_int(as_ptr(text)) + 16','def make(size):','  unsafe:','    return as_int(alloc(size))','def put(p, value):','  unsafe:','    store8(as_ptr(p), value)','def get(p):','  unsafe:','    return load8(as_ptr(p))',f'p = make({size})',f'for i in range({size}):','  put(p + i, 90)',f'f = [p + 16, {pitch}, {w}, {h}, {bpp}, '+', '.join(map(str,channels))+']',f'kfont.fill(f, 0, 0, {w}, {h}, 7)']
        def pixel(x,y,color):
            if 0<=x<w and 0<=y<h:
                for channel,shift in zip(channels,[16,8,0]):want[16+y*pitch+x*bpp+channel]=(color>>shift)&255
        for y in range(h):
            for x in range(w):pixel(x,y,7)
        rng=random.Random(907)
        for i in range(22):
            text=rng.choice(['HI','Hi A','A\nI','@ H','?','']);scale=rng.randrange(1,5);x=rng.randrange(-25,50);y=rng.randrange(-25,35);color=0x125690+i
            lines.append(f'kfont.draw_bytes(f, {x}, {y}, address('+json.dumps(text)+f'), {len(text)}, {color}, {scale})');cx,cy=x,y
            for ch in text:
                if ch=='\n':cx=x;cy+=8*scale;continue
                for row,bits in enumerate(forms.get(ch.upper(),forms['?'])):
                    for col in range(5):
                        if bits & (1<<(4-col)):
                            for dy in range(scale):
                                for dx in range(scale):pixel(cx+col*scale+dx,cy+row*scale+dy,color)
                cx+=6*scale
        invalid=['kfont.draw_bytes(f,0,0,p,1,1,0)','kfont.draw_bytes(f,0,0,p,1,1,true)','kfont.draw_bytes(f,0,0,p,1,-1,1)','kfont.draw_bytes(f,0,0,p,-1,1,1)','kfont.draw_bytes(f,0,0,p,1025,1,1)','kfont.draw_bytes(f,0,0,0,0,1,1)','kfont.draw_bytes(f,0,0,p,true,1,1)','kfont.draw_bytes(f,1048577,0,p,1,1,1)']
        for call in invalid:lines+=['try:','  '+call,'except:','  print "rejected"']
        lines+=['out = []',f'for i in range({size}):','  append(out, get(p + i))','print out','span = make(5)','put(span,72)','put(span + 1,10)','put(span + 2,73)','put(span + 3,0)','put(span + 4,255)',f'kfont.fill(f,0,0,{w},{h},7)','before = make(1)','n = 0','while n < 1000:','  kfont.draw_bytes(f,0,0,span,5,0x125690,2)','  n = n + 1','after = make(1)','print after - before','out = []',f'for i in range({size}):','  append(out, get(p + i))','print out','print "KFONT DONE"']
        source=d/'source.holy';source.write_text('\n'.join(lines)+'\n');image=d/'image'
        with contextlib.redirect_stdout(io.StringIO()):rc=build_xkernel(str(source),str(image))
        assert not rc
        r=subprocess.run([str(driver),str(source),str(d/'native')],env=env,capture_output=True,timeout=90)
        assert not r.returncode and (d/'native').read_bytes()==image.read_bytes(),r.stderr[-250:];passed+=1
        serial=d/'serial';serial.unlink(missing_ok=True)
        p=ql.launch(['-kernel',str(image),'-serial','file:'+str(serial),'-display','none','-monitor','none','-nic','none'],serial=serial,label=str(d/'kfont_bytes'))
        try:
            end=time.monotonic()+20;out=''
            while time.monotonic()<end:
                out=serial.read_text(errors='replace')if serial.exists()else ''
                if 'KFONT DONE\n'in out:break
                if p.poll() is not None:p.alive(out)
                time.sleep(.1)
        finally:p.stop()
        first=str(want)
        for y in range(h):
            for x in range(w):pixel(x,y,7)
        cx=cy=0
        for ch in 'H\nI??':
            if ch=='\n':cx=0;cy+=16;continue
            for row,bits in enumerate(forms[ch]):
                for col in range(5):
                    if bits & (1<<(4-col)):
                        for dy in range(2):
                            for dx in range(2):pixel(cx+col*2+dx,cy+row*2+dy,0x125690)
            cx+=12
        expected='rejected\n'*len(invalid)+first+'\n16\n'+str(want)+'\nKFONT DONE\n'
        assert out==expected,(bpp,out[-100:],expected[-100:]);passed+=1
        if bpp==4 and os.environ.get('HS_TEST_BYTE_FONT_IMAGE'):
            from PIL import Image
            actual=json.loads(out.splitlines()[len(invalid)+2])
            image=Image.new('RGB',(w,h))
            image.putdata([tuple(actual[16+y*pitch+x*bpp+c]for c in channels)for y in range(h)for x in range(w)])
            image.resize((w*8,h*8),Image.Resampling.NEAREST).save(os.environ['HS_TEST_BYTE_FONT_IMAGE'])
print(f'{passed}/{passed} raw byte font guarded RGB24/32 native-image/QEMU pixel gates')
