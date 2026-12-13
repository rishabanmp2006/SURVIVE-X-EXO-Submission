#pragma once
// Included by exo_gl.cpp, which provides EGL/GLES, resource ownership and check().
namespace odyssey {
struct Vec { float x,y,z; };
inline Vec operator+(Vec a,Vec b) { return {a.x+b.x,a.y+b.y,a.z+b.z}; }
inline Vec operator-(Vec a,Vec b) { return {a.x-b.x,a.y-b.y,a.z-b.z}; }
inline Vec operator*(Vec a,float s) { return {a.x*s,a.y*s,a.z*s}; }
inline float dot(Vec a,Vec b) { return a.x*b.x+a.y*b.y+a.z*b.z; }
inline Vec cross(Vec a,Vec b) {
    return {a.y*b.z-a.z*b.y,a.z*b.x-a.x*b.z,a.x*b.y-a.y*b.x};
}
inline Vec normal(Vec a) { return a*(1.f/std::sqrt(dot(a,a))); }
struct Vertex { Vec position, color; };
using Mesh=std::vector<Vertex>;
inline void triangle(Mesh &m,Vec a,Vec b,Vec c,Vec color) {
    m.insert(m.end(),{{a,color},{b,color},{c,color}});
}
inline void quad(Mesh &m,Vec a,Vec b,Vec c,Vec d,Vec col) {
    triangle(m,a,b,c,col); triangle(m,a,c,d,col);
}
inline void tube(Mesh &m,Vec a,Vec b,float ra,float rb,Vec col,int sides=8) {
    Vec axis=normal(b-a);
    Vec right=normal(cross(axis,std::abs(axis.y)>.8f ? Vec{1,0,0} : Vec{0,1,0}));
    Vec tangent=cross(axis,right);
    for (int i=0;i<sides;++i) {
        float angle=i*6.2831853f/sides, next=(i+1)*6.2831853f/sides;
        Vec s=right*std::cos(angle)+tangent*std::sin(angle);
        Vec t=right*std::cos(next)+tangent*std::sin(next);
        quad(m,a+s*ra,b+s*rb,b+t*rb,a+t*ra,col);
        if (i>0 && i+1<sides) {
            triangle(m,a+right*ra,a+t*ra,a+s*ra,col);
            triangle(m,b+right*rb,b+s*rb,b+t*rb,col);
        }
    }
}
inline void box(Mesh &m,Vec lo,Vec hi,Vec col) {
    const Vec p[]={{lo.x,lo.y,lo.z},{hi.x,lo.y,lo.z},{hi.x,hi.y,lo.z},{lo.x,hi.y,lo.z},
                   {lo.x,lo.y,hi.z},{hi.x,lo.y,hi.z},{hi.x,hi.y,hi.z},{lo.x,hi.y,hi.z}};
    const int faces[][4]={{0,1,2,3},{5,4,7,6},{4,0,3,7},{1,5,6,2},{3,2,6,7},{4,5,1,0}};
    for (const auto &f:faces) quad(m,p[f[0]],p[f[1]],p[f[2]],p[f[3]],col);
}
inline void look(Vec eye,Vec direction,Vec up,float *view) {
    Vec f=normal(direction), r=normal(cross(f,up)), u=cross(r,f);
    const float m[]={r.x,u.x,-f.x,0,r.y,u.y,-f.y,0,r.z,u.z,-f.z,0,
                     -dot(r,eye),-dot(u,eye),dot(f,eye),1};
    std::memcpy(view,m,sizeof m);
}
inline void model(float *m,Vec p,float radians=0,float vertical=1) {
    float s=std::sin(radians),c=std::cos(radians);
    const float a[]={c,-s,0,0,s*vertical,c*vertical,0,0,0,0,1,0,p.x,p.y,p.z,1};
    std::memcpy(m,a,sizeof a);
}

struct Part {
    GLuint vao=0;
    GLsizei count=0;
    void upload(const Mesh &vertices) {
        GLuint vbo;
        glGenVertexArrays(1,&vao);
        glBindVertexArray(vao);
        glGenBuffers(1,&vbo);
        glBindBuffer(GL_ARRAY_BUFFER,vbo);
        glBufferData(GL_ARRAY_BUFFER,vertices.size()*sizeof(Vertex),vertices.data(),GL_STATIC_DRAW);
        glVertexAttribPointer(0,3,GL_FLOAT,GL_FALSE,sizeof(Vertex),nullptr);
        glVertexAttribPointer(1,3,GL_FLOAT,GL_FALSE,sizeof(Vertex),
                              reinterpret_cast<void *>(sizeof(Vec)));
        glEnableVertexAttribArray(0);
        glEnableVertexAttribArray(1);
        count=static_cast<GLsizei>(vertices.size());
    }
};

constexpr char vertex[] = R"GLSL(#version 300 es
layout(location=0) in vec3 position;
layout(location=1) in vec3 pigment;
uniform mat4 model, view, projection;
out vec3 color, world;
out float depth;
void main(){
    vec4 p=model*vec4(position,1.);
    world=p.xyz;
    color=pigment;
    vec4 e=view*p;
    depth=-e.z;
    gl_Position=projection*e;
})GLSL";
constexpr char fragment[] = R"GLSL(#version 300 es
precision highp float;
in vec3 world,color;
in float depth;
uniform sampler2D lunar;
uniform int material;
out vec4 pixel;
void main(){
    if (material==2) { pixel=vec4(color,1.); return; }
    vec3 n=normalize(cross(dFdx(world),dFdy(world)));
    if (material==1 && n.y<0.) n=-n;
    float sun=max(dot(n,normalize(vec3(-.8,.51,-.4))),0.);
    float light=(material==0 ? .38 : .19)+.85*sun;
    vec3 base=color;
    if (material==1) {
        float t=texture(lunar,world.xz*.0057).r;
        float detail=texture(lunar,world.xz*.028).r;
        base*=.57+1.25*t+.32*detail;
    }
    vec3 haze=vec3(.25,.222,.19);
    float distanceFade=material==1 ? smoothstep(145.,430.,depth)*.40 : 0.;
    pixel=vec4(mix(base*light,haze,distanceFade),1.);
})GLSL";

struct Scene {
    GLuint program=0;
    GLint modelId,viewId,projectionId,materialId;
    Part terrain, rocks, craft, exhaust, pad, guide, cockpit;
    void init(const float *heights,const uint8_t *lroc) {
        program=glCreateProgram();
        for (const auto &shader : {compile(GL_VERTEX_SHADER,vertex),compile(GL_FRAGMENT_SHADER,fragment)}) {
            glAttachShader(program,shader);
            glDeleteShader(shader);
        }
        glLinkProgram(program);
        GLint ok=0;
        glGetProgramiv(program,GL_LINK_STATUS,&ok);
        check(ok,"ODYSSEY shader link");
        glUseProgram(program);
        modelId=glGetUniformLocation(program,"model");
        viewId=glGetUniformLocation(program,"view");
        projectionId=glGetUniformLocation(program,"projection");
        materialId=glGetUniformLocation(program,"material");
        GLuint texture;
        glGenTextures(1,&texture);
        glBindTexture(GL_TEXTURE_2D,texture);
        glTexImage2D(GL_TEXTURE_2D,0,GL_R8,1024,512,0,GL_RED,GL_UNSIGNED_BYTE,lroc);
        glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_MIN_FILTER,GL_LINEAR_MIPMAP_LINEAR);
        glGenerateMipmap(GL_TEXTURE_2D);

        const auto point=[&](int x,int z) {
            return Vec{float(x*5-320),heights[z*129+x],float(z*5-320)};
        };
        Mesh mesh;
        mesh.reserve(128*128*6);
        for (int z=0;z<128;++z) for (int x=0;x<128;++x) {
            float tone=.955f+.045f*std::sin(x*48.1f+z*71.2f);
            quad(mesh,point(x,z),point(x,z+1),point(x+1,z+1),point(x+1,z),
                 Vec{.69f,.64f,.58f}*tone);
        }
        terrain.upload(mesh);
        mesh.clear();
        uint32_t seed=17;
        const auto rand=[&]() { seed=seed*1664525u+1013904223u; return (seed>>8)/16777216.f; };
        for (int i=0;i<230;++i) {
            int x=17+int(rand()*96),z=16+int(rand()*91);
            Vec p=point(x,z);
            if (dot(Vec{p.x,0,p.z},Vec{p.x,0,p.z})<430 || std::abs(p.z)<6) continue;
            float r=.35f+rand()*1.65f;
            tube(mesh,p-Vec{0,.17f,0},p+Vec{r*.22f,r*.62f,0},r,r*.33f,{.40f,.36f,.32f},5);
        }
        rocks.upload(mesh);
        mesh.clear();
        const Vec gold{.85f,.48f,.16f}, steel{.73f,.78f,.80f}, dark{.25f,.28f,.31f};
        tube(mesh,{0,1.1f,0},{0,2.3f,0},1.42f,1.42f,gold);
        tube(mesh,{0,2.3f,0},{0,3.9f,0},1.37f,.86f,steel,6);
        box(mesh,{-.78f,2.85f,.58f},{.78f,3.55f,1.11f},{.13f,.28f,.38f});
        box(mesh,{-.88f,3.55f,.61f},{.88f,3.60f,1.13f},steel);
        box(mesh,{-.055f,2.91f,1.11f},{.055f,3.54f,1.14f},steel);
        box(mesh,{-.52f,1.45f,1.37f},{.52f,1.8f,1.49f},steel);
        box(mesh,{-1.4f,1.4f,-.48f},{1.4f,1.83f,.66f},steel);
        tube(mesh,{0,.59f,0},{0,1.17f,0},.59f,.37f,dark);
        tube(mesh,{.48f,3.50f,.24f},{.82f,4.49f,.24f},.045f,.028f,steel,5);
        tube(mesh,{.82f,4.48f,.24f},{.90f,4.57f,.24f},.23f,.09f,steel,7);
        for (int x : {-1,1}) for (int z : {-1,1}) {
            Vec foot{2.23f*x,.12f,1.88f*z};
            tube(mesh,{.78f*x,2.02f,.69f*z},foot,.10f,.11f,steel,5);
            tube(mesh,{.84f*x,1.20f,.74f*z},foot+Vec{0,.27f,0},.07f,.07f,gold,5);
            tube(mesh,foot-Vec{0,.12f,0},foot,.38f,.32f,steel,6);
        }
        craft.upload(mesh);
        mesh.clear();
        tube(mesh,{0,-1.46f,0},{0,.08f,0},.03f,.44f,{.93f,.49f,.20f},7);
        tube(mesh,{0,-1.66f,0},{0,-.09f,0},.01f,.19f,{.92f,.86f,.64f},6);
        exhaust.upload(mesh);
        mesh.clear();
        const Vec paint{.93f,.80f,.39f};
        for (int x : {-1,1}) for (int z : {-1,1}) {
            const float x0=x*11.8f,z0=z*7.f;
            box(mesh,{x0-.18f,.04f,z0-.22f},{x0+.18f,.10f,z0+.22f},paint);
            float xe=x0-x*3.3f, ze=z0-z*2.25f;
            box(mesh,{std::min(x0,xe),.04f,z0-.16f},{std::max(x0,xe),.08f,z0+.16f},paint);
            box(mesh,{x0-.16f,.04f,std::min(z0,ze)},{x0+.16f,.08f,std::max(z0,ze)},paint);
            box(mesh,{x0-.19f,.08f,z0-.19f},{x0+.19f,.42f,z0+.19f},{.30f,.80f,.79f});
        }
        box(mesh,{-2.1f,.04f,-.14f},{2.1f,.08f,.14f},paint);
        box(mesh,{-.14f,.04f,-1.4f},{.14f,.08f,1.4f},paint);
        pad.upload(mesh);
        mesh.clear();
        // Physical guide beacons beyond the pad remain visible from altitude.
        for (int z=57;z>=44;z-=3) for (int x : {62,66}) {
            Vec p=point(x,z);
            box(mesh,p+Vec{-.32f,0,-.32f},p+Vec{.32f,.92f,.32f},{.30f,.71f,.69f});
            box(mesh,p+Vec{-.16f,.92f,-.16f},p+Vec{.16f,1.15f,.16f},{.64f,.95f,.91f});
        }
        guide.upload(mesh);
        mesh.clear();
        // Cabin struts are real geometry close to the camera eye.
        const Vec trim{.13f,.16f,.18f}, rim{.42f,.45f,.42f};
        for (int s : {-1,1}) {
            tube(mesh,{s*.71f,-.39f,-.92f},{s*.99f,.43f,-1.10f},.046f,.065f,trim,4);
            tube(mesh,{s*.72f,-.38f,-.93f},{s*.995f,.42f,-1.11f},.012f,.018f,rim,4);
        }
        box(mesh,{-.98f,-.54f,-1.49f},{.98f,-.38f,-.89f},trim);
        box(mesh,{-.85f,-.386f,-.99f},{.85f,-.373f,-.958f},rim);
        for (float x : {-.58f,-.50f,-.42f,.42f,.50f,.58f}) {
            box(mesh,{x,-.377f,-1.17f},{x+.035f,-.365f,-1.11f},{.22f,.61f,.49f});
        }
        cockpit.upload(mesh);
    }
    void draw(const Part &part,int material,const float *matrix) const {
        glUniform1i(materialId,material);
        glUniformMatrix4fv(modelId,1,GL_FALSE,matrix);
        glBindVertexArray(part.vao);
        glDrawArrays(GL_TRIANGLES,0,part.count);
    }
    void render(const Flight &f,int w,int h) const {
        glUseProgram(program);
        glViewport(0,0,w,h);
        glClearColor(.015f,.021f,.032f,1.f);
        glClear(GL_COLOR_BUFFER_BIT|GL_DEPTH_BUFFER_BIT);
        float view[16], pose[16];
        float pitch = f.cockpit ? .52f : .51f;
        // Look further down when approaching the pad from a high descent.
        pitch+=std::min(.23f,std::max(0.f,(f.altitude-12)*.004f));
        float roll=f.angle*.0174532925f;
        float bank=f.cockpit ? roll*.65f : 0;
        float lead=std::max(-7.f,std::min(7.f,f.vx*.6f));
        Vec eye=f.cockpit ? Vec{f.x,f.altitude+3.3f,.18f}
                          : Vec{f.x+6+lead*.15f,f.altitude+5.4f,16.4f};
        Vec direction={f.cockpit ? lead*.015f : -.31f,-pitch,-1};
        look(eye,direction,{std::sin(bank),std::cos(bank),0},view);
        const float near=.16f,far=580.f, scale=f.cockpit ? 1.31f : 1.48f;
        const float projection[]={scale*h/w,0,0,0,0,scale,0,0,0,0,(far+near)/(near-far),-1,
                                  0,0,2*near*far/(near-far),0};
        glUniformMatrix4fv(projectionId,1,GL_FALSE,projection);
        glUniformMatrix4fv(viewId,1,GL_FALSE,view);
        model(pose,{0,0,0});
        draw(terrain,1,pose);
        draw(rocks,0,pose);
        draw(guide,2,pose);
        model(pose,{0,0,0});
        pose[0]=f.zone/24.f;
        draw(pad,2,pose);
        if (f.cockpit) {
            glClear(GL_DEPTH_BUFFER_BIT);
            model(view,{0,0,0});
            glUniformMatrix4fv(viewId,1,GL_FALSE,view);
            model(pose,{0,0,0});
            draw(cockpit,2,pose);
        } else {
            model(pose,{f.x,f.altitude,0},roll);
            draw(craft,0,pose);
            if (f.throttle>0) {
                float size=.28f+f.throttle*2.4f;
                Vec nozzle={f.x+.55f*std::sin(roll),f.altitude+.55f*std::cos(roll),0};
                model(pose,nozzle,roll,size);
                draw(exhaust,2,pose);
            }
        }
    }
};
}
