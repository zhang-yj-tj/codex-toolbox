'use strict';
// Fixed stdlib helper for Python's loopback receiver. No key in argv or logs.
const crypto=require('crypto');let input='';
process.stdin.on('data',chunk=>{input+=chunk;if(Buffer.byteLength(input)>16*1024*1024)process.exit(2);});
process.stdin.on('end',()=>{
  try{
    const data=JSON.parse(input),key=crypto.createHash('sha256').update(data.secret).digest(),aad=Buffer.from(data.source_id+'|'+data.origin);
    if(data.mode==='encrypt'){
      const iv=crypto.randomBytes(12),cipher=crypto.createCipheriv('aes-256-gcm',key,iv);cipher.setAAD(aad);
      const body=Buffer.concat([cipher.update(JSON.stringify(data.payload)),cipher.final()]);
      process.stdout.write(JSON.stringify({iv:iv.toString('base64'),ciphertext:body.toString('base64'),tag:cipher.getAuthTag().toString('base64')}));
    }else if(data.mode==='decrypt'){
      const iv=Buffer.from(data.envelope.iv,'base64'),tag=Buffer.from(data.envelope.tag,'base64');if(iv.length!==12||tag.length!==16)throw Error('invalid envelope');
      const decipher=crypto.createDecipheriv('aes-256-gcm',key,iv);decipher.setAAD(aad);decipher.setAuthTag(tag);
      process.stdout.write(Buffer.concat([decipher.update(Buffer.from(data.envelope.ciphertext,'base64')),decipher.final()]));
    }else throw Error('invalid mode');
  }catch{process.stderr.write('Authenticated local snapshot processing failed');process.exitCode=2;}
});
