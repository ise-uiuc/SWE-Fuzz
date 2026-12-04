import pytest
from test_r1_wire import *
from test_r1_decryption import CHS, SHS, log13
from test_r1_ech import ech_config, outer_hello


@pytest.mark.parametrize('cipher,mode,algorithm,keylen,taglen,digest', [
    (0x1301,9,7,16,16,'sha256'),(0x1302,9,9,32,16,'sha384'),
    (0x1303,10,316,32,16,'sha256'),(0x1304,8,7,16,16,'sha256'),(0x1305,8,7,16,8,'sha256')])
@pytest.mark.parametrize('damage',['valid','bad_tag','missing_secret'])
def test_tls13_early_data_trial_decryption(run_cli,tmp_path,cipher,mode,algorithm,keylen,taglen,digest,damage):
    secret=b'\x55'*hashlib.new(digest).digest_size
    def early(seq,data):
        clear=data+b'\x17';hdr=b'\x17\x03\x03'+u16(len(clear)+taglen)
        nonce=(int.from_bytes(label(secret,'iv',12,digest),'big')^seq).to_bytes(12,'big')
        return hdr+aes(label(secret,'key',keylen,digest),clear,mode,nonce,hdr,taglen,algorithm)
    app=b'GET /early HTTP/1.1\r\nHost: example.test\r\n\r\n'
    first=early(0,app)
    if damage=='bad_tag': first=first[:-1]+bytes([first[-1]^1])
    ch=client_hello(ext(43,b'\x02\x03\x04')+ext(42,b'')+ext(45,b'\x01\x01'),cipher)
    messages=[(False,record(22,ch)),(False,first),(False,early(1,b'GET /second HTTP/1.1\r\n\r\n')),
        (True,record(22,server_hello(ext(43,u16(0x304)),cipher))),
        (False,record(23,b'bad ending record'))]
    cap=tcp_capture(tmp_path/'early.pcap',messages)
    keys=tmp_path/'keys';keys.write_text('' if damage=='missing_secret' else 'CLIENT_EARLY_TRAFFIC_SECRET '+CRANDOM.hex()+' '+secret.hex()+'\n')
    debug=tmp_path/'debug';export=tmp_path/'export'
    r=cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-o','tls.keylog_file:'+str(keys),
          '-o','tls.debug_file:'+str(debug),'-2','-V','--export-tls-session-keys',export,'-z','follow,tls,ascii,0')
    assert r.exit_code==0,r.stderr
    if damage=='valid':
        assert 'GET /early HTTP/1.1' in r.stdout
        assert 'GET /second HTTP/1.1' in r.stdout
        assert 'Early data decryption succeeded, cipher = '+hex(cipher) in debug.read_text()
        assert export.read_text()=='CLIENT_EARLY_TRAFFIC_SECRET '+CRANDOM.hex()+' '+secret.hex()+'\n'
    else:
        assert ('Trial decryption of early data failed!' if damage=='bad_tag' else 'Missing secrets, early data decryption not possible!') in debug.read_text()
        assert 'GET /early HTTP/1.1' not in r.stdout


HRR=bytes.fromhex('cf21ad74e59a6111be1d8c021e65b891c2a211167abb8c5e079e09e2c8a8339c')


@pytest.mark.parametrize('retry',[False,True])
@pytest.mark.parametrize('accepted',[False,True])
def test_ech_acceptance_confirmation_and_hello_retry(run_cli,tmp_path,retry,accepted):
    config=ech_config();secret=b'\xaa'*32
    ie=ext(0,vec(b'\0'+vec(b'private.test')))+ext(43,b'\x02\x03\x04')+ext(0xfe0d,b'\x01')
    inner=client_hello(ie,0x1301)
    ch=outer_hello(inner[4:],config,secret)
    se=ext(43,u16(0x304))+ext(51,u16(29) if retry else u16(29)+vec(b's'*32))
    if retry:
        sh0=server_hello(se+ext(0xfe0d,b'\0'*8)+ext(44,vec(b'cookie')),0x1301,random=HRR)
        transcript=hs(254,hashlib.sha256(inner).digest())+sh0
    else:
        sh0=server_hello(se,0x1301,random=SRANDOM[:24]+b'\0'*8)
        transcript=inner+sh0
    prk=hmac.new(b'\0'*32,CRANDOM,'sha256').digest()
    confirm=label(prk,'hrr ech accept confirmation' if retry else 'ech accept confirmation',8,context=hashlib.sha256(transcript).digest())
    wire_confirm=confirm if accepted else b'\xff'*8
    sh=server_hello(se+ext(0xfe0d,wire_confirm)+ext(44,vec(b'cookie')),0x1301,random=HRR) if retry else server_hello(se,0x1301,random=SRANDOM[:24]+wire_confirm)
    messages=[(False,record(22,ch)),(True,record(22,sh))]
    if retry:
        messages.append((False,record(22,outer_hello(inner[4:],config,secret,sequence=int(accepted)))))
    cap=tcp_capture(tmp_path/'ech-confirm.pcap',messages)
    text='ECH_SECRET '+CRANDOM.hex()+' '+secret.hex()+'\nECH_CONFIG '+CRANDOM.hex()+' '+config.hex()+'\n'
    keys=tmp_path/'keys';keys.write_text(text)
    export=tmp_path/'export'
    r=cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-o','tls.keylog_file:'+str(keys),'-2','-V','--export-tls-session-keys',export)
    assert r.exit_code==0,r.stderr
    assert ('Calculated ECH Confirmation matches Server Random bytes, ECH was accepted' if accepted else 'Calculated ECH Confirmation does not match Server Random bytes, ECH was rejected') in r.stdout
    assert set(export.read_text().splitlines())==set(text.splitlines())
    if retry: assert 'HelloRetryRequest magic' in r.stdout


@pytest.mark.parametrize('variant',['valid','extensions','unknown_version','odd_suites','empty_suites','empty_list'])
def test_ech_retry_configuration_list(run_cli,tmp_path,variant):
    config=ech_config()
    if variant in ('extensions','odd_suites','empty_suites'):
        suites=u16(1)+u16(1)+(b'x' if variant=='odd_suites' else b'') if variant!='empty_suites' else b''
        contents=b'\x01'+u16(32)+vec(b'k'*32)+vec(suites)+b'\0'+vec(b'public.test',1)+vec(b'abc' if variant=='extensions' else b'')
        config=u16(0xfe0d)+vec(contents)
    if variant=='unknown_version': config=u16(0xffff)+config[2:]
    retry=vec(b'' if variant=='empty_list' else config)
    ch=client_hello(ext(43,b'\x02\x03\x04'),0x1301)
    sh=server_hello(ext(43,u16(0x304)),0x1301)
    cap=tcp_capture(tmp_path/'config.pcap',[(False,record(22,ch)),(True,record(22,sh)),
        (True,tls13_record(SHS,0,hs(8,vec(ext(0xfe0d,retry))),22))])
    keys=tmp_path/'keys';keys.write_text(log13())
    r=cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-o','tls.keylog_file:'+str(keys),'-2','-V')
    assert r.exit_code==0,r.stderr
    if variant in ('valid','extensions','odd_suites'): assert 'public.test' in r.stdout
    elif variant=='unknown_version': assert 'Unsupported/unknown ECHConfig version 0xffff' in r.stdout
    elif variant=='empty_suites': assert 'Vector length 0 is smaller than minimum 4' in r.stdout
    else: assert 'Vector length 0 is smaller than minimum 1' in r.stdout


def test_tls_secret_export_all_labels(run_cli,tmp_path):
    master='CLIENT_RANDOM '+CRANDOM.hex()+' '+('99'*48)+'\n'
    allkeys=master+log13()
    ch=client_hello(ext(43,b'\x02\x03\x04'),0x1301)
    cap=tcp_capture(tmp_path/'export.pcap',[(False,record(22,ch)),(True,record(22,server_hello(ext(43,u16(0x304)),0x1301))),
        (True,tls13_record(SHS,0,hs(8,b'\0\0')+hs(20,b'v'*32),22)),(False,tls13_record(CHS,0,hs(20,b'v'*32),22))])
    keys=tmp_path/'keys';keys.write_text(allkeys)
    exported=tmp_path/'exported'
    r=cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-o','tls.keylog_file:'+str(keys),'--export-tls-session-keys',exported,'-V')
    assert r.exit_code==0,r.stderr
    assert set(exported.read_text().splitlines())==set(allkeys.splitlines())
