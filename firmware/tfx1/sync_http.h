#pragma once
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include <strings.h>

namespace sync_http {
constexpr size_t maxBody=32768;
struct Budget {
  uint32_t start, progress, firstMs;
  Budget(uint32_t start,uint32_t progress,uint32_t firstMs):start(start),progress(progress),firstMs(firstMs) {}
  bool received=false;
  bool expired(uint32_t now) const {
    return now-start >= firstMs+30000u || now-progress >= (received ? 12000u : firstMs);
  }
  void advanced(uint32_t now) { received=true; progress=now; }
};

enum class State { Status, Headers, Fixed, UntilClose, Size, Chunk, Cr, Lf, Trailers, Done, Error };
struct Response {
  State state=State::Status;
  char line[1536];
  size_t used=0, headerBytes=0, left=0, bytes=0;
  int code=0, length=-1;
  bool chunked=false, close=false;
  const char *error="none";

  bool fail(const char *why) { state=State::Error; error=why; return false; }
  bool done() const { return state==State::Done; }
  bool eof() { if(state==State::UntilClose) state=State::Done; return done() || fail("truncated"); }

  static bool number(const char *s,unsigned base,size_t &out) {
    out=0;
    if(!*s) return false;
    for(;*s;++s) {
      unsigned d;
      if(*s>='0' && *s<='9') d=*s-'0';
      else if(*s>='a' && *s<='f') d=*s-'a'+10;
      else if(*s>='A' && *s<='F') d=*s-'A'+10;
      else return false;
      if(d>=base || out>(maxBody-d)/base) return false;
      out=out*base+d;
    }
    return true;
  }

  bool nextLine() {
    if(state==State::Status) {
      if((strncmp(line,"HTTP/1.1 ",9) && strncmp(line,"HTTP/1.0 ",9)) ||
         used<12 || line[9]<'1' || line[9]>'5' || line[10]<'0' || line[10]>'9' ||
         line[11]<'0' || line[11]>'9' || (used>12 && line[12]!=' ')) return fail("status");
      code=(line[9]-'0')*100+(line[10]-'0')*10+line[11]-'0';
      close=line[7]=='0';
      if(code!=200) { close=true; state=State::Done; } else state=State::Headers;
      return true;
    }
    if(state==State::Size) {
      char *ext=strchr(line,';');
      if(ext) *ext=0;
      if(!number(line,16,left) || left>maxBody-bytes) return fail("chunk_size");
      state=left ? State::Chunk : State::Trailers;
      return true;
    }
    if(!used) {
      if(state==State::Trailers) state=State::Done;
      else if(chunked && length>=0) return fail("framing");
      else if(chunked) state=State::Size;
      else if(length<0) { close=true; state=State::UntilClose; }
      else { left=length; state=left ? State::Fixed : State::Done; }
      return true;
    }
    char *value=strchr(line,':');
    if(!value || value==line) return fail("header");
    *value++=0;
    while(*value==' ' || *value=='\t') ++value;
    char *end=value+strlen(value);
    while(end>value && (end[-1]==' ' || end[-1]=='\t')) *--end=0;
    if(state==State::Trailers) return true;
    if(!strcasecmp(line,"Content-Length")) {
      size_t n;
      if(!number(value,10,n) || (length>=0 && size_t(length)!=n)) return fail("length");
      length=int(n);
    } else if(!strcasecmp(line,"Transfer-Encoding")) {
      if(strcasecmp(value,"chunked") || chunked) return fail("transfer");
      chunked=true;
    } else if(!strcasecmp(line,"Connection") && !strcasecmp(value,"close")) close=true;
    return true;
  }

  template<class Sink> bool feed(const char *in,size_t n,Sink append) {
    while(n && !done()) {
      if(state==State::Fixed || state==State::Chunk || state==State::UntilClose) {
        size_t take=state==State::UntilClose || n<left ? n : left;
        if(take>maxBody-bytes) return fail("oversize");
        if(!append(in,take)) return fail("memory");
        bytes+=take; in+=take; n-=take;
        if(state!=State::UntilClose && !(left-=take))
          state=state==State::Chunk ? State::Cr : State::Done;
        continue;
      }
      char c=*in++; --n;
      if(state==State::Cr || state==State::Lf) {
        if(c!=(state==State::Cr ? '\r' : '\n')) return fail("chunk_crlf");
        state=state==State::Cr ? State::Lf : State::Size;
        continue;
      }
      if(state!=State::Size && ++headerBytes>8192) return fail("headers");
      if(c=='\n') {
        if(!used || line[used-1]!='\r') return fail("line");
        line[--used]=0;
        if(!nextLine()) return false;
        used=0;
      } else {
        if(c==0 || used+1>=sizeof line) return fail("line");
        line[used++]=c;
      }
    }
    if(n && code==200) return fail("extra");
    return true;
  }
};
}
