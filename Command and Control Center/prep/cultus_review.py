import base64
import csv
import html
import io
import json
from pathlib import Path

import av
from PIL import Image
from common import *

PICKS = {'A1-CH2':None,'A1-CH5':4326,'B1-CH5':342,'B1-CH6':1179,'B1-CH7':52,'B1-CH8':288,
         'B1-CH9':123,'B2-CH2':2,'B2-CH5':882,'B2-CH7':812,'B3-CH2':638,'B3-CH3':4857,
         'B3-CH4':593,'B3-CH6':596,'B4-D06':19843,'B4-D07':182,'B4-D08':6128,'C1-D02':723,
         'C1-D06':3132,'C1-D07':246,'C1-D08':1700,'C2-D02':5901,'C2-D04':370,'C2-D05':2244,
         'C2-D06':1950,'C3-D01':1339,'C3-D02':1019,'C3-D06':888,'C3-D07':2992,'C3-D08':4590,
         'C4-D01':719,'C4-D04':1674,'C4-D08':1241,'C4-D03':714}
NOTES = {'A1-CH2':'Distant and no supported track. Choose a visible candidate only if you can identify it.',
         'B2-CH5':'Track 874 is another likely fragment.',
         'B2-CH7':'Capture clock estimated. Center comes from the source-frame alignment.',
         'C1-D06':'3138 is a possible continuation.',
         'C1-D08':'1699 and 1700 look similar; distant and provisional.',
         'C2-D02':'5901 and 5912 are probable fragments.',
         'C2-D04':'371 is a possible continuation.',
         'C2-D06':'Blurred and uncertain.',
         'C3-D02':'1023, 1028, 1033 may be parts of the same passage.',
         'C3-D07':'2993 and 2994 may be parts of the same passage.',
         'C4-D03':'Dev reference. Track 714, ALL row 54043. Pending confirmation.'}
FIELDS = ['proposal_id','camera','clip_stem','proposed_track_id','selected_track_id','verdict','notes']


def frame_at(source, elapsed):
    with av.open(str(source)) as cont:
        video=cont.streams.video[0]
        video.thread_type='SLICE'
        video.codec_context.thread_count=1
        origin=next(cont.decode(video)).pts
        best=None
        for rewind in (1, 10, 60, 180):
            cont.seek(origin+int(max(0,elapsed-rewind)/video.time_base),stream=video)
            for frame in cont.decode(video):
                if frame.pts is None:
                    continue
                ts=float((frame.pts-origin)*video.time_base)
                if best is None or abs(ts-elapsed)<abs(best[0]-elapsed):
                    best=(ts,frame)
                if ts>elapsed+0.25:
                    break
            if best is not None and abs(best[0]-elapsed)<=0.25:
                break
        if best is None or abs(best[0]-elapsed)>0.25:
            raise ValueError(f'No nearby source frame {source} at {elapsed}; nearest {best[0] if best else None}')
        return best[0],best[1].to_image()


def thumb(source, size):
    if isinstance(source,Image.Image):
        image=source
    else:
        with Image.open(source) as im:
            image=im.convert('RGB')
    image.thumbnail(size)
    dest=io.BytesIO()
    image.convert('RGB').save(dest,format='JPEG',quality=83)
    return 'data:image/jpeg;base64,'+base64.b64encode(dest.getvalue()).decode()


def tag(img, desc):
    return f'<figure><img loading="lazy" src="{img}" alt="{html.escape(desc)}"><figcaption>{html.escape(desc)}</figcaption></figure>'


def main():
    inv=clip_inventory()
    proposals=[]
    cards=[]
    deps = {BATCH, CAP/'Capture Index.csv', PACK, DEMO}
    for n,r in enumerate(capture_rows(inv),1):
        cam,stem,t=r['camera'],r['clip_stem'],r['pts_s']
        clip=inv[cam,stem]
        root=Path(clip['canonical_output'])
        tracks_path,crops_path=root/'Data/tracks.csv',root/'Data/crops.csv'
        deps.update([tracks_path,crops_path,r['image'],r['clock_source'],clip['source']])
        tr=[x for x in rows(tracks_path) if x['track_class']=='car' and
            float(x['first_s'])<=t+3 and float(x['last_s'])>=t-3]
        crops=rows(crops_path)
        selected=PICKS[cam]
        assert selected is None or any(int(x['track_id'])==selected for x in tr),cam
        tr.sort(key=lambda x:(int(x['track_id'])!=selected,int(x['track_id'])))
        options=[]
        tiles=[]
        for x in tr:
            id_=int(x['track_id'])
            best=root/x['best_crop'] if x['best_crop'] else None
            near=sorted((c for c in crops if int(c['track_id'])==id_),key=lambda c:abs(float(c['elapsed_s'])-t))
            paths=list(dict.fromkeys(([best] if best else []) + ([root/near[0]['path']] if near and id_==selected else [])))
            options.append({'track_id':id_,'first_s':float(x['first_s']),'last_s':float(x['last_s']),
                            'best_crop':str(best) if best else None,
                            'shown_crops':[str(q) for q in paths if q.is_file()]})
            for q in paths:
                if q.is_file():
                    deps.add(q)
                    tiles.append(tag(thumb(q,(260,172)),f'#{id_} · {q.name}'+(' · proposal' if id_==selected else '')))
            if not paths:
                tiles.append(f'<div>#{id_} · no saved crop</div>')
        id_=f'CULTUS-P0-{n:02}'
        at, frame=frame_at(clip['source'],t)
        r={**r,'proposal_id':id_,'source':clip['source'],'source_frame_pts':at,'proposed_track_id':selected,
           'candidates':options,'status':'candidate','notes':NOTES.get(cam,'Provisional match from context pack §11.')}
        proposals.append(r)
        e=html.escape
        a=e(id_)
        options_html=''.join(f'<option value="{o["track_id"]}"'+(' selected' if o['track_id']==selected else '')+
                            f'>#{o["track_id"]}</option>' for o in options)
        meta={'proposal_id':id_,'camera':cam,'clip_stem':stem,'proposed_track_id':selected}
        cards.append(f'<section id="{a}" data-row="{e(json.dumps(meta),quote=True)}">'
                     f'<h2>{a} · {e(cam)} · {e(r["overlay_clock"])}</h2><p>{e(stem)} · PTS {at:.3f} s · {e(r["time_basis"])}<br>{e(r["notes"])}</p>'
                     f'<div class="pair">{tag(thumb(r["image"],(640,365)),"Provided screenshot")}'
                     f'{tag(thumb(frame,(640,365)),f"Original footage frame at {at:.3f} s")}</div>'
                     f'<div class="grid">{"".join(tiles)}</div>'
                     f'<label>Track <select class="track"><option value="">No selection</option>{options_html}</select></label> '
                     '<label>Verdict <select class="verdict"><option value="">Unreviewed</option><option>same</option>'
                     '<option>different</option><option>unsure</option></select></label> '
                     '<label>Notes <input class="notes"></label></section>')
    save(OUT/'cultus_proposals.json',proposals)
    with (OUT/'Cultus_Link_Review.csv').open('w',encoding='utf-8-sig',newline='') as file:
        writer=csv.DictWriter(file,fieldnames=FIELDS)
        writer.writeheader()
        for r in proposals:
            writer.writerow({f:r[f] for f in FIELDS[:4]})
    document='''<!doctype html><meta charset="utf-8"><title>Safe City Anchorage · Cultus review</title>
<style>body{font:16px system-ui;max-width:1360px;margin:2rem auto;padding:0 1rem;color:#111827}
section{border-top:1px solid #cbd5e1;padding:1rem 0 2rem}header{position:sticky;top:0;background:#fff;padding:.5rem 0;z-index:1}
figure{margin:0}img{max-width:100%;max-height:360px;object-fit:contain;background:#eef2f7}
.pair{display:grid;grid-template-columns:1fr 1fr;gap:1rem}.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(195px,1fr));gap:.75rem;margin:1rem 0}button,select,input{font:inherit;padding:.35rem}
</style><header><h1>Cultus link review</h1><p>Compare the screenshot, source frame and track views. Select a track and mark a verdict, then export the CSV.</p><button id="export">Export review CSV</button> <span id="progress"></span></header>'''+''.join(cards)+'''
<script>
const fields=["proposal_id","camera","clip_stem","proposed_track_id","selected_track_id","verdict","notes"];
const sections=[...document.querySelectorAll("section")];
const key="safecity-cultus-review-v1";
let saved={};
try { saved=JSON.parse(localStorage.getItem(key)||"{}"); } catch {}
function collect(){
  return sections.map(s=>({...JSON.parse(s.dataset.row),selected_track_id:s.querySelector(".track").value,
    verdict:s.querySelector(".verdict").value,notes:s.querySelector(".notes").value}));
}
function record(){
  const data=collect(); document.getElementById("progress").textContent=data.filter(r=>r.verdict).length+" / "+data.length+" reviewed";
  try { localStorage.setItem(key,JSON.stringify(Object.fromEntries(data.map(r=>[r.proposal_id,r])))); } catch {}
}
for(const s of sections){
  const r=saved[s.id]; if(r){s.querySelector(".track").value=r.selected_track_id;s.querySelector(".verdict").value=r.verdict;s.querySelector(".notes").value=r.notes;}
  s.addEventListener("change",record);
}
record();
document.getElementById("export").onclick=()=>{
  const q=v=>'"'+String(v??"").replaceAll('"','""')+'"';
  const csv=fields.join(",")+"\\r\\n"+collect().map(r=>fields.map(f=>q(r[f])).join(",")).join("\\r\\n")+"\\r\\n";
  const url=URL.createObjectURL(new Blob(["\\ufeff",csv],{type:"text/csv;charset=utf-8"}));
  const a=document.createElement("a");a.href=url;a.download="Cultus_Link_Review_completed.csv";a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
};
</script>'''
    (OUT/'Cultus_Link_Review.html').write_text(document,encoding='utf-8')
    print(f'Review written for {len(proposals)} captures, hashing image and footage sources',flush=True)
    provenance(['cultus_proposals.json','Cultus_Link_Review.csv','Cultus_Link_Review.html'],
               ['proposal records, candidate track spans and image paths',','.join(FIELDS),
                'self-contained HTML; exported CSV uses the review template fields'],deps,__file__)


if __name__=='__main__':
    main()
