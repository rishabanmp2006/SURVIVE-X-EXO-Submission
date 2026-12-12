#version 300 es
precision highp float;
uniform sampler2D albedo;
uniform vec3 sun;
uniform vec3 site;
in vec2 tex;
in vec3 normal;
out vec4 color;
void main() {
    vec3 n = normalize(normal);
    float light = max(dot(n,sun),0.);
    float value = texture(albedo,tex).r * (.12 + 1.38*sqrt(light));
    float d = length(n-site);
    float marker = 1.-smoothstep(.005,.005+max(.0001,fwidth(d)),abs(d-.028));
    color = vec4(mix(vec3(value),vec3(1.,.68,.19),marker),1.);
}
