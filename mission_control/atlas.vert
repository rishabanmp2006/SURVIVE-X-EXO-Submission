#version 300 es
layout(location=0) in vec2 uv;
uniform vec3 camera; // east longitude, latitude (radians), vertical magnification
uniform float aspect;
out vec2 tex;
out vec3 normal;
void main() {
    float lon = (uv.x - .5) * 6.28318530718;
    float lat = (.5 - uv.y) * 3.14159265359;
    normal = vec3(sin(lon)*cos(lat), sin(lat), cos(lon)*cos(lat));
    tex = uv;
    float a = lon - camera.x;
    float c = cos(camera.y), s = sin(camera.y);
    float z = cos(a)*cos(lat);
    vec3 p = vec3(sin(a)*cos(lat), c*sin(lat)-s*z, s*sin(lat)+c*z);
    gl_Position = vec4(p.xy * vec2(1./aspect,1.) * camera.z, -p.z*.9, 1.);
}
