"""Bounded clear DASH manifest planning; no network, entities or key processing."""
import json
import math
import re
import sys
from urllib.parse import urljoin, urlsplit
import xml.etree.ElementTree as ET


def seconds(value):
    match = re.fullmatch(r'P(?:(\d+(?:\.\d+)?)D)?(?:T(?:(\d+(?:\.\d+)?)H)?(?:(\d+(?:\.\d+)?)M)?(?:(\d+(?:\.\d+)?)S)?)?', value or '')
    return sum(float(v or 0)*factor for v,factor in zip(match.groups(),[86400,3600,60,1])) if match else None


def children(node, tag):
    return [c for c in node if c.tag.rsplit('}',1)[-1] == tag]


def one(node, tag):
    return next(iter(children(node,tag)),None)


def address(base, value):
    url = urljoin(base,value)
    parsed = urlsplit(url)
    if len(url)>16384 or parsed.scheme not in {'http','https'} or parsed.username or parsed.password:
        raise ValueError('Only HTTP(S) media URLs without embedded credentials are supported')
    return url


def expand(template, representation, bandwidth, number=0, time=0):
    placeholder='__DOLLAR_ESCAPE__'
    value=template.replace('$$',placeholder)
    def substitute(match):
        field,width=match.groups()
        item={'RepresentationID':representation,'Bandwidth':bandwidth,'Number':number,'Time':time}[field]
        return str(item).zfill(int(width)) if width else str(item)
    value=re.sub(r'\$(RepresentationID|Bandwidth|Number|Time)(?:%0(\d+)d)?\$',substitute,value)
    if '$' in value:raise ValueError('Unsupported DASH template variable')
    return value.replace(placeholder,'$')


def plan(xml, url, limit=1000):
    if len(xml.encode())>8*1024*1024 or re.search(r'<!DOCTYPE|<!ENTITY',xml,re.I):
        raise ValueError('Oversized or entity-bearing MPD is not accepted')
    root=ET.fromstring(xml)
    if root.tag.rsplit('}',1)[-1]!='MPD' or sum(1 for _ in root.iter())>20000:
        raise ValueError('Invalid or oversized MPD tree')
    duration=seconds(root.get('mediaPresentationDuration'))
    live=root.get('type','static')=='dynamic'
    output=[]
    def base(node,parent):
        item=one(node,'BaseURL')
        return address(parent,(item.text or '').strip()) if item is not None else parent
    root_base=base(root,url)
    periods=children(root,'Period')
    for pi,period in enumerate(periods):
        period_duration=seconds(period.get('duration'))
        start=seconds(period.get('start')) or 0
        if period_duration is None and pi+1<len(periods):
            next_start=seconds(periods[pi+1].get('start'))
            if next_start is not None:period_duration=next_start-start
        if period_duration is None and duration is not None:period_duration=max(0,duration-start)
        period_base=base(period,root_base)
        for ai,adaptation in enumerate(children(period,'AdaptationSet')):
            adaptation_base=base(adaptation,period_base)
            for ri,rep in enumerate(children(adaptation,'Representation')):
                levels=[root,period,adaptation,rep]
                rep_base=base(rep,adaptation_base)
                attrs={}
                for node in levels:attrs.update(node.attrib)
                rid=rep.get('id',str(ri));bandwidth=int(rep.get('bandwidth','0'))
                mime=attrs.get('mimeType','');kind=attrs.get('contentType') or mime.split('/')[0]
                protected=any(children(node,'ContentProtection') for node in levels)
                item={'period':pi,'adaptation':ai,'id':rid,'bandwidth':bandwidth,'kind':kind,'mime_type':mime,'codecs':attrs.get('codecs',''),'width':rep.get('width'),'height':rep.get('height'),'language':attrs.get('lang'),'protected':protected,'segments':[],'period_duration':period_duration,'period_start':start,'truncated':False}
                selected=None;selected_tag=None
                for node in reversed(levels):
                    for tag in ['SegmentTemplate','SegmentList','SegmentBase']:
                        element=one(node,tag)
                        if element is not None:selected=element;selected_tag=tag;break
                    if selected is not None:break
                if selected_tag=='SegmentTemplate':
                    template={};timeline=None
                    for node in levels:
                        element=one(node,'SegmentTemplate')
                        if element is not None:
                            template.update(element.attrib)
                            if one(element,'SegmentTimeline') is not None:timeline=one(element,'SegmentTimeline')
                    scale=int(template.get('timescale','1'));number=int(template.get('startNumber','1'));pto=int(template.get('presentationTimeOffset','0'))
                    if scale<=0:raise ValueError('Invalid DASH timescale')
                    item.update(timescale=scale,presentation_time_offset=pto)
                    if template.get('initialization'):item['initialization']={'url':address(rep_base,expand(template['initialization'],rid,bandwidth))}
                    stamps=[]
                    if timeline is not None:
                        cursor=0;nodes=children(timeline,'S')
                        for si,node in enumerate(nodes):
                            cursor=int(node.get('t',cursor));d=int(node.get('d','0'));repeat=int(node.get('r','0'))
                            if d<=0 or repeat < -1:raise ValueError('Invalid DASH timeline')
                            if repeat==-1:
                                end=int(nodes[si+1].get('t')) if si+1<len(nodes) and nodes[si+1].get('t') is not None else (int(period_duration*scale)+pto if period_duration is not None else None)
                                if end is None:item['needs_observed_segments']=True;break
                                repeat=max(0,math.ceil((end-cursor)/d)-1)
                            for _ in range(min(repeat+1,limit+1)):
                                stamps.append((cursor,d));cursor+=d
                                if len(stamps)>limit:break
                            if len(stamps)>limit:break
                    elif not live and period_duration is not None and int(template.get('duration','0'))>0:
                        d=int(template['duration']);stamps=[(pto+i*d,d) for i in range(min(math.ceil(period_duration*scale/d),limit+1))]
                    else:item['needs_observed_segments']=True
                    item['truncated']=len(stamps)>limit
                    for t,d in stamps[:limit]:
                        item['segments'].append({'url':address(rep_base,expand(template.get('media',''),rid,bandwidth,number,t)),'time':t,'duration':d});number+=1
                elif selected_tag=='SegmentList':
                    item['timescale']=int(selected.get('timescale','1'));item['duration']=int(selected.get('duration','0'))
                    init=one(selected,'Initialization')
                    if init is not None:item['initialization']={'url':address(rep_base,init.get('sourceURL','')),'range':init.get('range')}
                    rows=children(selected,'SegmentURL');item['truncated']=len(rows)>limit
                    item['segments']=[{'url':address(rep_base,s.get('media','')),'range':s.get('mediaRange')} for s in rows[:limit]]
                elif selected_tag=='SegmentBase' or one(rep,'BaseURL') is not None or one(adaptation,'BaseURL') is not None:
                    item['single_file']={'url':rep_base}
                else:item['needs_observed_segments']=True
                output.append(item)
                if len(output)>500:raise ValueError('Too many DASH representations')
                if sum(len(r['segments']) for r in output)>50000:raise ValueError('DASH segment planning limit')
    return {'kind':'dash','live':live,'duration_seconds':duration,'representations':output,'protected':any(r['protected'] for r in output)}


if __name__=='__main__':
    try:
        raw=sys.stdin.buffer.read(12*1024*1024+1)
        if len(raw)>12*1024*1024:raise ValueError('Manifest request too large')
        args=json.loads(raw);result=plan(args['xml'],args['url'],int(args.get('limit',1000)))
        print(json.dumps(result,ensure_ascii=False))
    except Exception:
        print(json.dumps({'error':'DASH_MANIFEST_UNSUPPORTED_OR_INVALID'}));raise SystemExit(2)
