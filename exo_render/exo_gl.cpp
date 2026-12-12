#include "exo_gl.h"
#include <EGL/egl.h>
#include <GLES3/gl3.h>
#include <algorithm>
#include <cstring>
#include <atomic>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <memory>
#include <stdexcept>
#include <vector>

using Clock = std::chrono::steady_clock;
// eglTerminate affects every context sharing this display. Serialize ownership.
static std::atomic_flag in_use = ATOMIC_FLAG_INIT;
static thread_local char error[1024];
static void check(bool ok, const char *message) {
    if (!ok) throw std::runtime_error(message);
}
static GLuint compile(GLenum type, const char *source) {
    GLuint shader = glCreateShader(type);
    glShaderSource(shader, 1, &source, nullptr);
    glCompileShader(shader);
    GLint ok = 0;
    glGetShaderiv(shader, GL_COMPILE_STATUS, &ok);
    if (!ok) {
        char log[768]{};
        glGetShaderInfoLog(shader, sizeof log, nullptr, log);
        throw std::runtime_error(log);
    }
    return shader;
}

#include "odyssey_scene.h"

struct Exo {
    EGLDisplay display = EGL_NO_DISPLAY;
    EGLContext context = EGL_NO_CONTEXT;
    EGLSurface surface = EGL_NO_SURFACE;
    int w, h;
    GLuint program = 0;
    GLsizei count = 0;
    std::vector<uint8_t> rgba;
    std::unique_ptr<odyssey::Scene> flight;

    ~Exo() {
        if (display == EGL_NO_DISPLAY) return;
        // All GL objects belong exclusively to this unshared context.
        if (context != EGL_NO_CONTEXT) {
            eglMakeCurrent(display, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
            eglDestroyContext(display, context);
        }
        if (surface != EGL_NO_SURFACE) eglDestroySurface(display, surface);
        eglTerminate(display);
    }
    void init() {
#ifdef EXO_TEST_ANGLE
        display = eglGetDisplay(EGL_DEFAULT_DISPLAY); // local ANGLE test
#else
        constexpr EGLenum surfacelessMesa = 0x31DD;
        display = eglGetPlatformDisplay(surfacelessMesa, nullptr, nullptr);
#endif
        check(display && eglInitialize(display, nullptr, nullptr), "EGL initialization");
        const EGLint attrs[] = {EGL_SURFACE_TYPE,EGL_PBUFFER_BIT,EGL_RENDERABLE_TYPE,
            EGL_OPENGL_ES3_BIT,EGL_DEPTH_SIZE,16,EGL_RED_SIZE,8,EGL_GREEN_SIZE,8,
            EGL_BLUE_SIZE,8,EGL_NONE};
        EGLConfig config;
        EGLint n = 0;
        check(eglChooseConfig(display,attrs,&config,1,&n) && n, "ES3 depth config");
        const EGLint size[] = {EGL_WIDTH,w,EGL_HEIGHT,h,EGL_NONE};
        surface = eglCreatePbufferSurface(display,config,size);
        const EGLint version[] = {EGL_CONTEXT_CLIENT_VERSION,3,EGL_NONE};
        check(surface && eglBindAPI(EGL_OPENGL_ES_API), "EGL pbuffer");
        context = eglCreateContext(display,config,EGL_NO_CONTEXT,version);
        check(context && eglMakeCurrent(display,surface,surface,context), "EGL context");
        glViewport(0,0,w,h);
        glEnable(GL_DEPTH_TEST);
        rgba.resize(w*h*4);
    }
    void sphere(const uint8_t *gray, const char *vs, const char *fs, bool rgb) {
        program = glCreateProgram();
        glAttachShader(program, compile(GL_VERTEX_SHADER,vs));
        glAttachShader(program, compile(GL_FRAGMENT_SHADER,fs));
        glLinkProgram(program);
        GLint linked = 0;
        glGetProgramiv(program,GL_LINK_STATUS,&linked);
        check(linked, "ATLAS shader link");
        glUseProgram(program);
        glUniform1f(glGetUniformLocation(program,"aspect"),float(w)/h);
        std::vector<float> uv;
        std::vector<uint16_t> indices;
        for (int y=0; y<=64; ++y) for (int x=0; x<=128; ++x) {
            uv.insert(uv.end(), {x/128.f,y/64.f});
            if (x && y) {
                uint16_t i = y*129+x;
                for (int offset : {130,129,0,130,0,1}) indices.push_back(i-offset);
            }
        }
        count = indices.size();
        GLuint buffers[2], texture;
        glGenBuffers(2,buffers);
        glBindBuffer(GL_ARRAY_BUFFER,buffers[0]);
        glBufferData(GL_ARRAY_BUFFER,uv.size()*sizeof(float),uv.data(),GL_STATIC_DRAW);
        glVertexAttribPointer(0,2,GL_FLOAT,GL_FALSE,0,nullptr);
        glEnableVertexAttribArray(0);
        glBindBuffer(GL_ELEMENT_ARRAY_BUFFER,buffers[1]);
        glBufferData(GL_ELEMENT_ARRAY_BUFFER,count*sizeof(uint16_t),indices.data(),GL_STATIC_DRAW);
        glGenTextures(1,&texture);
        glBindTexture(GL_TEXTURE_2D,texture);
        glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_WRAP_T,GL_CLAMP_TO_EDGE);
        glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_MIN_FILTER,GL_LINEAR_MIPMAP_LINEAR);
        glTexImage2D(GL_TEXTURE_2D,0,rgb ? GL_RGB8 : GL_R8,rgb ? 512 : 1024,
                     rgb ? 256 : 512,0,rgb ? GL_RGB : GL_RED,GL_UNSIGNED_BYTE,gray);
        glGenerateMipmap(GL_TEXTURE_2D);
        check(glGetError()==GL_NO_ERROR,"mesh or texture upload");
    }
};

extern "C" const char *exo_error() { return error; }
extern "C" void exo_close(Exo *r) { if (r) { delete r; in_use.clear(); } }
extern "C" Exo *exo_open(int w,int h,const uint8_t *gray,size_t bytes,const char *vs,const char *fs) {
    if (in_use.test_and_set()) {
        snprintf(error,sizeof error,"renderer already active");
        return nullptr;
    }
    try {
        check(w>0 && h>0 && w<=1024 && h<=1024 && gray && (bytes==524288 || bytes==512*256*3) && vs && fs,
              "invalid dimensions, shaders or LROC data");
        auto r = std::make_unique<Exo>();
        r->w=w;
        r->h=h;
        r->init();
        r->sphere(gray,vs,fs,bytes==512*256*3);
        return r.release();
    } catch (const std::exception &e) {
        in_use.clear();
        snprintf(error,sizeof error,"%s",e.what());
        return nullptr;
    }
}
static int read_frame(Exo *r,int width,int height,uint16_t *out,Timing *t,Clock::time_point start) {
    glFinish(); // separate completed draw from readback in diagnostics
    auto drawn = Clock::now();
    glReadPixels(0,0,width,height,GL_RGBA,GL_UNSIGNED_BYTE,r->rgba.data());
    auto read = Clock::now();
    if (glGetError()!=GL_NO_ERROR) {
        snprintf(error,sizeof error,"GLES draw/read failed");
        return 0;
    }
    for (int y=0;y<height;++y) {
        auto p=r->rgba.data()+4*width*(height-1-y);
        for (int x=0;x<width;++x,p+=4)
            *out++ = ((p[0]&248)<<8) | ((p[1]&252)<<3) | (p[2]>>3);
    }
    using Ms = std::chrono::duration<double,std::milli>;
    *t = {Ms(drawn-start).count(),Ms(read-drawn).count(),Ms(Clock::now()-read).count()};
    return 1;
}

extern "C" Exo *exo_open_flight(int w,int h,const uint8_t *gray,size_t bytes,
                                 const float *ground,size_t samples) {
    if (in_use.test_and_set()) {
        snprintf(error,sizeof error,"renderer already active");
        return nullptr;
    }
    try {
        check(w>0 && h>0 && w<=1024 && h<=1024 && gray && bytes==524288 && ground &&
              samples==129*129,"invalid ODYSSEY assets or viewport");
        auto r=std::make_unique<Exo>();
        r->w=w; r->h=h;
        r->init();
        r->flight=std::make_unique<odyssey::Scene>();
        r->flight->init(ground,gray);
        check(glGetError()==GL_NO_ERROR,"ODYSSEY mesh upload");
        return r.release();
    } catch (const std::exception &e) {
        in_use.clear();
        snprintf(error,sizeof error,"%s",e.what());
        return nullptr;
    }
}
extern "C" int exo_flight_frame(Exo *r,int w,int h,Flight f,uint16_t *out,size_t pixels,Timing *t) {
    if (!r || !r->flight || w<1 || h<1 || w>r->w || h>r->h || !out || !t ||
        pixels<size_t(w*h) || eglGetCurrentContext()!=r->context ||
        !(std::abs(f.x)<=100000 && std::abs(f.altitude)<=100000 && std::abs(f.vx)<=10000 &&
          std::abs(f.angle)<=90 && f.throttle>=0 && f.throttle<=1 && f.zone>0 && f.zone<=30 &&
          (f.cockpit==0 || f.cockpit==1))) {
        snprintf(error,sizeof error,"invalid ODYSSEY frame or current context");
        return 0;
    }
    auto start=Clock::now();
    r->flight->render(f,w,h);
    return read_frame(r,w,h,out,t,start);
}

extern "C" int exo_frame_size(Exo *r, int width, int height, View v, uint16_t *out, size_t pixels, Timing *t) {
    if (!r || r->flight || width<1 || height<1 || width>r->w || height>r->h || !out || !t || pixels<size_t(width*height) || !(v.zoom>=.2 && v.zoom<=8)
        || !(std::abs(v.latitude)<=90 && std::abs(v.siteLatitude)<=90)
        || !std::isfinite(v.east) || !std::isfinite(v.sunEast) || !std::isfinite(v.siteEast)
        || eglGetCurrentContext()!=r->context) {
        snprintf(error,sizeof error,"invalid frame or current context");
        return 0;
    }
    constexpr float rad = .01745329252f;
    auto start = Clock::now();
    auto location = [r](const char *key){ return glGetUniformLocation(r->program,key); };
    glViewport(0,0,width,height);
    glUniform1f(location("aspect"),float(width)/height);
    glUniform3f(location("camera"),v.east*rad,v.latitude*rad,v.zoom);
    float a=v.siteEast*rad,b=v.siteLatitude*rad;
    glUniform3f(location("site"),sin(a)*cos(b),sin(b),cos(a)*cos(b));
    glUniform3f(location("sun"),sin(v.sunEast*rad),0,cos(v.sunEast*rad));
    glClear(GL_COLOR_BUFFER_BIT|GL_DEPTH_BUFFER_BIT);
    glDrawElements(GL_TRIANGLES,r->count,GL_UNSIGNED_SHORT,nullptr);
    return read_frame(r,width,height,out,t,start);
}

extern "C" int exo_frame(Exo *r, View v, uint16_t *out, size_t pixels, Timing *t) {
    return exo_frame_size(r,r ? r->w : 0,r ? r->h : 0,v,out,pixels,t);
}
