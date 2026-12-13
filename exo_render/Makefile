CXXFLAGS ?= -O3 -Wall -Wextra
libexo_gl.so: exo_gl.cpp exo_gl.h odyssey_scene.h
	$(CXX) $(CPPFLAGS) $(CXXFLAGS) -std=c++17 -fPIC -shared $< -o $@ $(LDFLAGS) -lEGL -lGLESv2
