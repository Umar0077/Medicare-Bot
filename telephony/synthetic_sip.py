"""Bounded Python 3.12 loopback SIP/PCMU endpoints for this private lab only.

Not a general softphone: one dialog, UDP localhost, MD5 digest, PCMU/8000,
fixed private proxy, no registration, redirects, DNS, REFER or outbound routes.
"""
import asyncio
import audioop
import hashlib
import re
import secrets
import struct
import time
import wave


def md5(text):
    return hashlib.md5(text.encode(),usedforsecurity=False).hexdigest()


def digest_fields(value):
    if not value.startswith('Digest '):
        raise ValueError('digest_required')
    return dict((key,quoted or bare) for key,quoted,bare in
                re.findall(r'(\w+)\s*=\s*(?:"([^"\r\n]*)"|([^,\s]+))',value[7:]))


def digest_response(user,secret,method,uri,fields):
    if fields.get('algorithm','MD5').upper()!='MD5':
        raise ValueError('unsupported_digest_algorithm')
    ha1=md5(user+':'+fields['realm']+':'+secret)
    ha2=md5(method+':'+uri)
    if fields.get('qop'):
        if fields['qop']!='auth':
            raise ValueError('unsupported_digest_qop')
        return md5(':'.join([ha1,fields['nonce'],fields['nc'],fields['cnonce'],'auth',ha2]))
    return md5(':'.join([ha1,fields['nonce'],ha2]))


def authorization(fields):
    # RFC digest token fields must not be emitted as quoted strings.
    keys=('username','realm','nonce','uri','response','algorithm','opaque','qop','nc','cnonce')
    return 'Digest '+','.join(k+'='+ (fields[k] if k in {'algorithm','qop','nc'} else '"'+fields[k]+'"')
                             for k in keys if k in fields)


def parse(data):
    if len(data)>16384 or b'\r\n\r\n' not in data:
        raise ValueError('invalid_sip_size_or_framing')
    head,body=data.split(b'\r\n\r\n',1)
    lines=head.decode('ascii').split('\r\n')
    headers={}
    for line in lines[1:]:
        key,value=line.split(':',1)
        key=key.strip().lower()
        if key in headers:
            raise ValueError('duplicate_sip_header')
        headers[key]=value.strip()
    if int(headers.get('content-length','0'))!=len(body):
        raise ValueError('sip_content_length_mismatch')
    return lines[0],headers,body


def sdp(port):
    return (f'v=0\r\no=lisa 1 1 IN IP4 127.0.0.1\r\ns=fictional-lab\r\n'
            f'c=IN IP4 127.0.0.1\r\nt=0 0\r\nm=audio {port} RTP/AVP 0\r\n'
            'a=rtpmap:0 PCMU/8000\r\na=ptime:20\r\na=sendrecv\r\n').encode()


def media_address(body,allowed):
    text=body.decode('ascii')
    connections=re.findall(r'(?m)^c=IN IP4 ([^\r\n]+)',text)
    media=re.findall(r'(?m)^m=audio (\d+) RTP/AVP ([^\r\n]+)',text)
    if connections!=['127.0.0.1'] or len(media)!=1 or '0' not in media[0][1].split():
        raise ValueError('nonloopback_or_unsupported_sdp')
    port=int(media[0][0])
    if port not in allowed:
        raise ValueError('unapproved_rtp_port')
    return ('127.0.0.1',port)


def contact_target(value):
    match=re.search(r'<?(sip:[A-Za-z0-9_.+-]+@127\.0\.0\.1:15061)(?:[;>]|$)',value)
    if not match: raise ValueError('nonloopback_dialog_target')
    return match[1]


def tag(value):
    match=re.search(r';tag=([^;\s>]+)',value)
    return match[1] if match else None


class Receiver(asyncio.DatagramProtocol):
    def __init__(self,callback): self.callback=callback;self.closed=asyncio.Event()
    def datagram_received(self,data,address): self.callback(data,address)
    def connection_lost(self,exc):self.closed.set()


class SyntheticEndpoint:
    def __init__(self,role,secret,*,answer_delay=0,proxy_port=15061,allowed_rtp=range(24100,24200)):
        if role not in {'caller','closer'} or not re.fullmatch('[a-f0-9]{48}',secret):
            raise ValueError('private_endpoint_credentials_required')
        if not 0<=answer_delay<=15 or proxy_port!=15061:
            raise ValueError('fixed_private_lab_required')
        self.role,self.secret,self.answer_delay=role,secret,answer_delay
        self.port=15062 if role=='caller' else 15063
        self.rtp_port=25062 if role=='caller' else 25063
        self.user='LAB_PARTICIPANT' if role=='caller' else 'LAB_CLOSER'
        self.proxy=('127.0.0.1',proxy_port)
        self.allowed_rtp=set(allowed_rtp)
        self.sip=self.rtp=None
        self.connected=asyncio.Event(); self.ended=asyncio.Event(); self.ringing=asyncio.Event()
        self.responses=asyncio.Queue(maxsize=32)
        self.tag=secrets.token_hex(8); self.call_id=secrets.token_hex(12)+'@127.0.0.1'
        self.cseq=1; self.dialog=None; self.invite=None; self.answer_task=None; self.tx_task=None
        self.remote=None; self.sequence=secrets.randbelow(65536); self.timestamp=secrets.randbits(32); self.ssrc=secrets.randbits(32)
        self.audio=asyncio.Queue(maxsize=1500)
        self.sent=bytearray(); self.received=bytearray(); self.rx_packets=self.tx_packets=0
        self.rx_seq=None; self.rx_ssrc=None; self.rejected=0; self.challenges=0; self.nonce=secrets.token_hex(20)
        self.acked=False; self.last_response=None; self.last_invite_key=None
        self.timeline=[]; self.started=time.monotonic(); self.on_pcm=None
        self.target=None
        self.pending_invite=None; self.invite_final=False; self.bye_acknowledged=False
        self.failure=None; self.hangup_lock=asyncio.Lock()
        self.sip_evidence=[];self.rejection=None

    def evidence(self,event,**fields):
        # Call sites supply only fixed labels, booleans and numeric protocol fields.
        # Never retain headers, identifiers, challenge values or digest responses.
        self.sip_evidence=(self.sip_evidence+[{'event':event,
            'seconds':round(time.monotonic()-self.started,3),**fields}])[-64:]

    def mark(self,event): self.timeline.append({'event':event,'seconds':round(time.monotonic()-self.started,3)})

    async def start(self):
        loop=asyncio.get_running_loop()
        self.sip,self.sip_protocol=await loop.create_datagram_endpoint(lambda:Receiver(self.on_sip),local_addr=('127.0.0.1',self.port))
        self.evidence('sip_bound',expected_loopback_endpoint=self.sip.get_extra_info('sockname')==('127.0.0.1',self.port))
        try:
            self.rtp,self.rtp_protocol=await loop.create_datagram_endpoint(lambda:Receiver(self.on_rtp),local_addr=('127.0.0.1',self.rtp_port))
        except BaseException:
            self.sip.close(); raise

    def reply(self,request,code,reason,body=b'',extra=None):
        _,h,_=request
        to=h['to'] if ';tag=' in h['to'] else h['to']+';tag='+self.tag
        fields={'Via':h['via'],'From':h['from'],'To':to,'Call-ID':h['call-id'],'CSeq':h['cseq'],
                'Contact':f'<sip:{self.user}@127.0.0.1:{self.port}>'}
        if body: fields['Content-Type']='application/sdp'
        fields.update(extra or {})
        fields['Content-Length']=str(len(body))
        wire=(f'SIP/2.0 {code} {reason}\r\n'+''.join(k+': '+v+'\r\n' for k,v in fields.items())+'\r\n').encode()+body
        self.sip.sendto(wire,self.proxy)
        return wire

    def request(self,method,uri,*,body=b'',extra=None,branch=None,cseq=None):
        branch=branch or 'z9hG4bK'+secrets.token_hex(8)
        fields={'Via':f'SIP/2.0/UDP 127.0.0.1:{self.port};branch={branch};rport',
                'Max-Forwards':'10','From':self.dialog['from'] if self.dialog else f'<sip:{self.user}@127.0.0.1>;tag={self.tag}',
                'To':self.dialog['to'] if self.dialog else '<'+uri+'>', 'Call-ID':self.call_id,
                'CSeq':f'{cseq or self.cseq} {method}', 'Contact':f'<sip:{self.user}@127.0.0.1:{self.port}>'}
        if body: fields['Content-Type']='application/sdp'
        fields.update(extra or {}); fields['Content-Length']=str(len(body))
        wire=(f'{method} {uri} SIP/2.0\r\n'+''.join(k+': '+v+'\r\n' for k,v in fields.items())+'\r\n').encode()+body
        self.sip.sendto(wire,self.proxy)
        return wire

    def on_sip(self,data,address):
        if address!=self.proxy: self.rejected+=1; return
        try:
            msg=parse(data); first,h,body=msg
            if first.startswith('SIP/2.0 '):
                if h.get('call-id')==self.call_id and self.connected.is_set() and first.startswith('SIP/2.0 200') and h.get('cseq','').endswith(' INVITE'):
                    if self.role!='caller' or not self.pending_invite or h['cseq']!=f'{self.pending_invite[2]} INVITE' or tag(h['to'])!=tag(self.dialog['to']):
                        raise ValueError('unmatched_invite_response')
                    self.request('ACK',self.target,cseq=int(h['cseq'].split()[0]))
                    return
                if h.get('call-id')==self.call_id and not self.responses.full(): self.responses.put_nowait(msg)
                return
            method,uri,_=first.split(' ')
            if method=='OPTIONS': self.reply(msg,200,'OK'); return
            if method=='INVITE' and self.role=='closer':
                self.evidence('closer_invite_received',authorization_present='authorization' in h)
                key=(h['call-id'],h['cseq'],h['via'])
                if key==self.last_invite_key and self.last_response:
                    self.sip.sendto(self.last_response,self.proxy); return
                fields=digest_fields(h['authorization']) if 'authorization' in h else None
                valid=fields and fields.get('username')=='LAB_CLOSER' and fields.get('realm')=='LISA_PRIVATE_LAB' and fields.get('nonce')==self.nonce and fields.get('uri')==uri
                valid=valid and secrets.compare_digest(fields.get('response',''),digest_response(fields['username'],self.secret,'INVITE',uri,fields))
                if not valid:
                    self.evidence('closer_authentication',accepted=False)
                    self.challenges+=1
                    if self.challenges>8: raise ValueError('auth_attempt_bound')
                    self.reply(msg,401,'Unauthorized',extra={'WWW-Authenticate':f'Digest realm="LISA_PRIVATE_LAB",nonce="{self.nonce}",algorithm=MD5,qop="auth"'})
                    return
                self.evidence('closer_authentication',accepted=True)
                if self.invite is not None: self.reply(msg,486,'Busy Here'); return
                self.remote=media_address(body,self.allowed_rtp)
                self.target=contact_target(h['contact'])
                self.call_id=h['call-id']; self.invite=msg
                self.dialog={'from':h['to']+';tag='+self.tag,'to':h['from']}
                self.last_invite_key=key
                self.last_response=self.reply(msg,180,'Ringing')
                self.ringing.set(); self.mark('authenticated_invite_ringing')
                self.answer_task=asyncio.create_task(self.answer())
                return
            if h.get('call-id')!=self.call_id: raise ValueError('unmatched_dialog')
            if method=='ACK':
                if not self.invite or h['cseq'].split()[0]!=self.invite[1]['cseq'].split()[0] or ';tag='+self.tag not in h['to']:
                    raise ValueError('unmatched_ack')
                self.acked=True; return
            if method=='CANCEL' and self.invite and not self.connected.is_set():
                if h['cseq'].split()[0]!=self.invite[1]['cseq'].split()[0] or h['via']!=self.invite[1]['via']:
                    raise ValueError('unmatched_cancel')
                self.reply(msg,200,'OK'); self.last_response=self.reply(self.invite,487,'Request Terminated')
                if self.answer_task: self.answer_task.cancel()
                self.ended.set(); self.mark('cancel_received'); return
            if method=='BYE':
                if not self.dialog or tag(h['from'])!=tag(self.dialog['to']) or tag(h['to'])!=tag(self.dialog['from']) or not re.fullmatch(r'\d+ BYE',h['cseq']):
                    raise ValueError('unmatched_bye')
                self.reply(msg,200,'OK'); self.ended.set(); self.mark('bye_received'); return
        except (ValueError,KeyError,UnicodeError): self.rejected+=1

    async def answer(self):
        await asyncio.sleep(self.answer_delay)
        if self.ended.is_set(): return
        self.last_response=self.reply(self.invite,200,'OK',sdp(self.rtp_port))
        self.connected.set(); self.mark('answered')
        self.tx_task=asyncio.create_task(self.transmit())
        for _ in range(12):
            await asyncio.sleep(.5)
            if self.acked or self.ended.is_set(): return
            self.sip.sendto(self.last_response,self.proxy)
        self.failure='ack_timeout'
        await self.hangup(); self.mark('ack_timeout')

    async def invite_call(self,ticket):
        try:
            await self._invite_call(ticket)
        except BaseException:
            await self.hangup()
            raise

    async def _invite_call(self,ticket):
        if self.role!='caller' or not re.fullmatch('[a-f0-9]{64}',ticket): raise ValueError('admission_ticket_required')
        uri='sip:79791@127.0.0.1:15061'
        extra={'X-Lisa-Ticket':ticket}; branch='z9hG4bK'+secrets.token_hex(8)
        wire=self.request('INVITE',uri,body=sdp(self.rtp_port),extra=extra,branch=branch)
        self.evidence('invite_sent',cseq=self.cseq,authorization=False,proxy_authorization=False)
        self.pending_invite=(uri,branch,self.cseq)
        async with asyncio.timeout(25):
            while not self.ended.is_set():
                try: msg=await asyncio.wait_for(self.responses.get(),1)
                except TimeoutError:
                    self.evidence('invite_retransmitted',cseq=self.cseq,authorization='Authorization' in extra)
                    self.sip.sendto(wire,self.proxy); continue
                first,h,body=msg
                if h.get('cseq')!=f'{self.cseq} INVITE': continue
                via_branch=re.search(r'(?:^|;)branch=([^;\s]+)',h.get('via',''))
                if not via_branch or via_branch[1]!=branch:
                    self.evidence('response_wrong_transaction',cseq=self.cseq)
                    continue
                code=int(first.split()[1])
                self.evidence('invite_response',status=code,cseq=self.cseq,
                    authorization_sent='Authorization' in extra,proxy_authorization_sent='Proxy-Authorization' in extra,
                    server_identifies_asterisk=h.get('server','').lower().startswith('asterisk'))
                if code<200:
                    if code>100:self.dialog={'from':h['from'],'to':h['to']}
                    continue
                self.invite_final=True
                self.dialog={'from':h['from'],'to':h['to']}
                self.request('ACK',contact_target(h['contact']) if code==200 else uri,cseq=self.cseq,branch=branch if code>=300 else None)
                if code in (401,407):
                    self.challenges+=1
                    if self.challenges>2: raise ValueError('caller_auth_rejected')
                    fields=digest_fields(h['www-authenticate' if code==401 else 'proxy-authenticate'])
                    self.evidence('digest_challenge',status=code,
                        algorithm_md5=fields.get('algorithm','MD5').upper()=='MD5',
                        realm_present=bool(fields.get('realm')),nonce_present=bool(fields.get('nonce')),
                        qop_offered=bool(fields.get('qop')),stale=fields.get('stale','').lower()=='true')
                    if fields.get('qop'):
                        if 'auth' not in fields['qop'].split(','): raise ValueError('unsupported_digest_qop')
                        fields.update(qop='auth',nc='00000001',cnonce=secrets.token_hex(8))
                    fields.update(username=self.user,uri=uri)
                    fields['response']=digest_response(self.user,self.secret,'INVITE',uri,fields)
                    extra['Authorization' if code==401 else 'Proxy-Authorization']=authorization(fields)
                    self.cseq+=1; self.dialog=None; branch='z9hG4bK'+secrets.token_hex(8)
                    wire=self.request('INVITE',uri,body=sdp(self.rtp_port),extra=extra,branch=branch)
                    self.evidence('invite_sent',cseq=self.cseq,authorization='Authorization' in extra,
                        proxy_authorization='Proxy-Authorization' in extra,digest_mode='md5_qop_auth' if fields.get('qop') else 'md5_legacy')
                    self.pending_invite=(uri,branch,self.cseq);self.invite_final=False
                    continue
                if code!=200:
                    self.rejection={'status':code,'phase':'after_digest_retry' if self.challenges else 'before_digest_challenge',
                        'challenge_count':self.challenges,'received_from':'private_return_pbx_15061',
                        'originating_hop':'unverified','cause':'not_established_by_status_code'}
                    raise ValueError('caller_invite_rejected_'+str(code))
                self.target=contact_target(h['contact'])
                self.connected.set(); self.mark('answered')
                self.remote=media_address(body,self.allowed_rtp)
                self.tx_task=asyncio.create_task(self.transmit())
                return
        raise ValueError('caller_disconnected_before_answer')

    def on_rtp(self,data,address):
        if address!=self.remote or not self.connected.is_set(): self.rejected+=1; return
        try:
            if len(data)<12 or data[0]>>6!=2 or data[1]&127!=0: raise ValueError()
            sequence,timestamp,ssrc=struct.unpack('!HII',data[2:12]); offset=12+4*(data[0]&15)
            if data[0]&16:
                if len(data)<offset+4: raise ValueError()
                offset+=4+4*struct.unpack('!H',data[offset+2:offset+4])[0]
            if data[0]&32 and not 0<data[-1]<=len(data)-offset:raise ValueError('invalid_rtp_padding')
            end=len(data)-(data[-1] if data[0]&32 else 0)
            if not offset<end or end-offset>1600: raise ValueError()
            if self.rx_ssrc is not None and ssrc!=self.rx_ssrc: raise ValueError()
            if self.rx_seq is not None and not 0<(sequence-self.rx_seq)%65536<32768: return
            self.rx_seq,self.rx_ssrc=sequence,ssrc
            pcm=audioop.ulaw2lin(data[offset:end],2)
            if len(self.received)+len(pcm)>8000*2*300: raise ValueError('recording_bound')
            self.received.extend(pcm); self.rx_packets+=1
        except (ValueError,struct.error): self.rejected+=1

    async def transmit(self):
        deadline=asyncio.get_running_loop().time()
        while not self.ended.is_set():
            try: pcm=self.audio.get_nowait()
            except asyncio.QueueEmpty: pcm=bytes(320)
            payload=audioop.lin2ulaw(pcm,2)
            wire=struct.pack('!BBHII',0x80,0,self.sequence,self.timestamp,self.ssrc)+payload
            self.rtp.sendto(wire,self.remote)
            telephone_pcm=audioop.ulaw2lin(payload,2)
            self.sent.extend(telephone_pcm); self.tx_packets+=1
            if len(self.sent)>8000*2*300:
                self.failure='call_duration_bound';await self.hangup();break
            if self.on_pcm: await self.on_pcm(telephone_pcm)
            self.sequence=(self.sequence+1)%65536; self.timestamp=(self.timestamp+160)%2**32
            deadline+=.02
            now=asyncio.get_running_loop().time()
            if deadline<now-.04: deadline=now+.02
            await asyncio.sleep(max(0,deadline-now))

    async def say(self,pcm):
        if len(pcm)>8000*2*25 or len(pcm)%2: raise ValueError('speech_bound')
        if not self.connected.is_set() or self.ended.is_set():raise ValueError('speech_without_live_dialog')
        async with asyncio.timeout(27):
            for start in range(0,len(pcm),320): await self.audio.put(pcm[start:start+320].ljust(320,b'\0'))
            while not self.audio.empty() and not self.ended.is_set():
                if self.tx_task and self.tx_task.done():raise ValueError('rtp_sender_stopped')
                await asyncio.sleep(.02)

    async def hangup(self):
        async with self.hangup_lock:
            await self._hangup()

    async def _hangup(self):
        if not self.connected.is_set() and self.pending_invite and not self.invite_final and not self.ended.is_set():
            uri,branch,sequence=self.pending_invite
            dialog=self.dialog;self.dialog=None
            self.request('CANCEL',uri,branch=branch,cseq=sequence)
            self.dialog=dialog
            self.mark('cancel_sent')
            # Receive final INVITE response; ACK even if answer races CANCEL.
            try:
                async with asyncio.timeout(2):
                    while True:
                        first,h,body=await self.responses.get()
                        if h.get('cseq')!=f'{sequence} INVITE' or int(first.split()[1])<200:continue
                        self.dialog={'from':h['from'],'to':h['to']}
                        if first.startswith('SIP/2.0 200'):
                            self.target=contact_target(h['contact']);self.connected.set()
                            self.request('ACK',self.target,cseq=sequence)
                        else:self.request('ACK',uri,branch=branch,cseq=sequence)
                        break
            except TimeoutError:self.failure='cancel_completion_unverified'
        if self.connected.is_set() and not self.ended.is_set():
            self.cseq+=1
            wire=self.request('BYE',self.target)
            for _ in range(3):
                try:
                    msg=await asyncio.wait_for(self.responses.get(),.5)
                    if msg[1].get('cseq')==f'{self.cseq} BYE' and msg[0].startswith('SIP/2.0 200'):
                        self.bye_acknowledged=True;break
                except TimeoutError: self.sip.sendto(wire,self.proxy)
            self.mark('bye_sent')
            if not self.bye_acknowledged:self.failure='bye_completion_unverified'
        self.ended.set()

    def save(self,path):
        for suffix,pcm in [('sent',self.sent),('received',self.received)]:
            with wave.open(str(path)+'-'+suffix+'.wav','wb') as stream:
                stream.setnchannels(1);stream.setsampwidth(2);stream.setframerate(8000);stream.writeframes(pcm)

    async def close(self):
        try:await self.hangup()
        except Exception:self.failure='endpoint_hangup_failure'
        for task in (self.answer_task,self.tx_task):
            if task: task.cancel()
        await asyncio.gather(*(t for t in (self.answer_task,self.tx_task) if t),return_exceptions=True)
        for transport in (self.rtp,self.sip):
            if transport: transport.abort()
        for name in ('rtp_protocol','sip_protocol'):
            protocol=getattr(self,name,None)
            if protocol: await asyncio.wait_for(protocol.closed.wait(),2)
