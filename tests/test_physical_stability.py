"""Host tests, including the actual sketch fragment callback with a fake clock."""
import json
from pathlib import Path
import subprocess
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

from app import Action, Screen, SURVIVEXApp
from deploy.unoq import package_stable as release
from exo_aegis import return_guidance
from exo_render.spi3 import capability, TransportError
from joystick_calibration import JoystickCalibrator
from touch_calibration import TARGETS_5, fit_profile, save_profile, transform
from unoq_bridge import BridgeLink
from wokwi.display_adapter import TFTDisplay


class Stability(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)

    def app(self):
        ui = SURVIVEXApp(storage_path=str(self.folder/'wp.json'), handheld=True)
        self.addCleanup(ui.close)
        ui.joy_calibrator = JoystickCalibrator(self.folder/'joy.json')
        ui.touch_path = self.folder/'touch.json'
        return ui

    def link(self):
        with patch.object(BridgeLink, '_worker'):
            link = BridgeLink(touch_points={'affine':[.08,0,0,0,.06,0]})
        self.addCleanup(link.close)
        link._new_session()
        link.sending = True
        return link

    def test_all_cards_encoder_and_joystick(self):
        ui = self.app()
        h = ui.handheld
        for move, select in ((Action.ENC_CW, Action.ENC_PRESS), (Action.RIGHT, Action.SELECT)):
            for index, target in enumerate(('CONTINGENCY','MISSION_AI','LUNAR_NAV','ECHO_LINK','exploration','STATUS')):
                h.go(Screen.HOME)
                h.carousel_idx = 0
                ui.render(TFTDisplay(handheld=True))
                for _ in range(index):
                    ui.handle_action(move)
                ui.handle_action(select)
                self.assertEqual(h.overlay or ui.current_screen.name, target)
                if index == 5:
                    self.assertEqual(h.page,9)
                ui.handle_action(Action.HOME)
                self.assertEqual(ui.current_screen,Screen.HOME)
        h.activate('quick_settings')
        ui.render(TFTDisplay(handheld=True))
        x,y,w,height,_ = next(t for t in h.targets if t[-1]=='system_settings')
        for phase, stamp in [('down',100),('up',100.1)]:
            h.contact(phase,x+w//2,y+height//2,stamp)
        self.assertEqual((ui.current_screen,h.page),(Screen.STATUS,9))

    def test_live_samples_only_and_mapping_persistence(self):
        ui=self.app()
        h=ui.handheld
        h.activate('joy_wizard')
        h.activate('joy_wiz_capture')
        self.assertEqual(h.joy_wiz_step,0)
        for xy in [(2000,2000),(3700,2000),(300,2000),(2000,300),(2000,3700)]:
            ui.joy_window=[(time.monotonic(),i,xy) for i in range(5)]
            h.activate('joy_wiz_capture')
        h.activate('joy_wiz_apply')
        h.activate('toggle_motion')
        h.activate('enc_inv_toggle')
        path=ui.joy_calibrator.cal_file
        loaded=JoystickCalibrator(path)
        self.assertTrue(loaded.profile.reduce_motion and loaded.profile.encoder_invert)
        self.assertEqual(loaded.classify_direction(3700,2000)[0],'UP')
        for bad in ({'center_x':0},{'trigger':2500},{'invert_y':'false'}):
            path.write_text(json.dumps(dict(schema=1,**loaded.mcu_config())|bad))
            self.assertFalse(loaded.load(path))
            self.assertEqual(loaded.classify_direction(3700,2000)[0],'UP')

    def test_touch_release_same_frame_and_backup(self):
        ui=self.app()
        link=self.link()
        h=ui.handheld
        save_profile(ui.touch_path,link.touch_points)
        h.activate('touch_cal_wiz')
        h.activate('touch_wiz_capture')
        self.assertEqual(h.touch_wiz_step,0)
        for frame,(x,y) in enumerate(TARGETS_5,1):
            ui.render(TFTDisplay(handheld=True))
            link.encoder.acknowledged=frame
            for i,phase in enumerate(('down','up','up')):
                link._event('touchraw',link.encoder.session,frame,f'{phase},{3800-y*14},{150+x*11}',frame*3+i)
            link.update(ui)
            self.assertEqual(h.touch_wiz_step,frame)
        h.activate('touch_wiz_save')
        saved=json.loads(ui.touch_path.read_text())
        self.assertEqual(transform(saved,3800-216*14,150+290*11),(290,216))
        with self.assertRaises(ValueError):
            fit_profile([(500,500)]*5)
        h.activate('restore_touch')
        self.assertEqual(json.loads(ui.touch_path.read_text()),link.touch_points)

    def test_tagged_retry_and_negotiation(self):
        link=self.link()
        bridge=Mock()
        link.tagged=True
        link.record_tag=0x7ffffff
        bridge.call.side_effect=['ERR:BUSY','OK','OK:READY','OK','OK:READY']
        link._transmit_records(bridge,['a'*80+'end','b'*80+'end'])
        self.assertEqual([c.args[2] for c in bridge.call.call_args_list],[18,18,18,34,34])
        bridge.call.side_effect=None
        bridge.call.return_value='SX3:2:960:2:73'
        self.assertEqual(capability(bridge,2,960),73)
        bridge.call.return_value='SX3:2:960:1:73'
        with self.assertRaises(TransportError):
            capability(bridge,2,960)

    def test_missing_return_vector(self):
        self.assertEqual(return_guidance(dict(distance_m=0,bearing_deg=None)),'0m @ bearing unavailable')
        self.assertEqual(return_guidance(dict(distance_m=None,bearing_deg=0)),'Distance unavailable @ 0 deg')
        self.assertNotIn('nan',return_guidance(dict(distance_m=float('nan'))))

    def test_package_selection_and_runtime(self):
        options=dict(fqbn='arduino:zephyr:unoq',customBuildProperties=release.FLAGS,hardwareFolders='/zephyr/1.1.0')
        (self.folder/'unoq_sketch.ino.bin').write_bytes(b'raw')
        with self.assertRaises(FileNotFoundError):
            release.firmware(self.folder,options)
        (self.folder/release.IMAGE).write_bytes(b'raw')
        with self.assertRaises(ValueError):
            release.firmware(self.folder,options)
        with self.assertRaises(ValueError):
            release.firmware(self.folder,options|dict(customBuildProperties=''))
        paths={str(p.relative_to(release.ROOT)) for p in release.runtime()}
        self.assertTrue({'handheld.py','joystick_calibration.py','unoq_app.py','unoq_bridge.py','exo_aegis.py',
                         'exo_odyssey.py','exo_render/odyssey_scene.h','mission_control/planet.frag',
                         'unoq_sketch/exo_stability.h','wokwi/display_adapter.py'} <= paths)
        self.assertFalse({'exo_pin.json','waypoints.json','calibration/joy_cal.json'} & paths)

    def test_router_path_order_and_cancel_guard(self):
        # Exercise the production transaction boundary without sudo or hardware.
        script = (release.ROOT/'deploy/unoq/activate_stable.sh').read_text()
        units = next(line for line in script.splitlines() if line.startswith('units='))
        funcs = script[script.index('no_jobs()'):script.index('if [[ $mode == activate')]
        stop = script[script.index("trap 'start_services' EXIT"):script.index('if [[ $mode == rollback')]
        fake = """
set -eu
sudo() {
  echo "$3 $4" >> actions
  if [[ $3 == stop && $4 == arduino-router.service && $scenario == canceled ]]; then return 1; fi
}
systemctl() {
  if [[ $1 == show ]]; then
    if [[ $2 == arduino-router.service && $scenario == raced ]]; then echo active; else echo inactive; fi
  fi
}
"""
        order = ['exo-v2.service','arduino-router-serial.path','arduino-router-serial.service','arduino-router.service']
        for scenario in ('normal','canceled','raced'):
            with tempfile.TemporaryDirectory() as work:
                result = subprocess.run(['bash','-c',fake+'scenario='+scenario+'\n'+units+'\n'+funcs+stop+'echo SWD >> actions'],
                                        cwd=work,capture_output=True)
                log=(Path(work)/'actions').read_text().splitlines()
                self.assertEqual(log[:4],['stop '+u for u in order])
                self.assertEqual(log[-4:],['start '+u for u in reversed(order)])
                self.assertEqual(result.returncode == 0, scenario == 'normal')
                self.assertEqual('SWD' in log, scenario == 'normal')

    def test_real_receiver_and_sensor_guards(self):
        folder=release.ROOT/'unoq_sketch'
        source=(folder/'unoq_sketch.ino').read_text()
        definitions=source[source.index('constexpr unsigned MaxRecord'):source.index('int drainSlot')]
        callback=source[source.index('String acceptPart('):source.index('// Rasterizer:')]
        harness=r"""
#include "exo_stability.h"
#include <cassert>
#include <string>
using String=std::string;
unsigned now=0;
unsigned millis(){return now;}
int recordMutex;
int K_MSEC(int n){return n;}
int k_mutex_lock(int*,int){return 0;}
void k_mutex_unlock(int*){}
""" + definitions + callback + r"""
int main(){
  assert(acceptPart(0,18,"old")=="OK");
  assert(acceptPart(0,34,"new")=="OK");
  assert(acceptPart(1,18,"stale")=="ERR:SEQ");
  assert(acceptPart(1,34,"same")=="OK:READY");
  assert(acceptPart(0,50,"next")=="OK");
  assert(acceptPart(1,50,"same")=="OK:READY");
  assert(String(recordSlots[0].buffer)=="newsame");
  assert(String(recordSlots[1].buffer)=="nextsame");
  assert(acceptPart(1,50,"same")=="OK:READY");
  assert(acceptPart(0,66,"full")=="ERR:BUSY");
  recordSlots[0]={};
  assert(acceptPart(0,66,"lost")=="OK");
  now=1001;
  assert(acceptPart(1,66,"late")=="ERR:SEQ");
  assert(acceptPart(0,2,"legacy")=="OK");
  assert(acceptPart(0,2,"restart")=="OK");
  assert(acceptPart(1,2,"end")=="OK:READY");
  assert(String(recordSlots[0].buffer)=="restartend");
  using namespace sx_stable;
  assert(nmea("$GPGGA,123519,4807.038,N,01131.000,E,1,08,0.9,545.4,M,46.9,M,,*47"));
  assert(!nmea("$GPGGA,123519*00"));
  assert(String(gpsState(6000,100,false,true,100))=="NO_DEVICE_DATA");
  assert(String(gpsState(6000,5999,true,true,100))=="NO_FIX");
  assert(String(gpsState(6000,5999,true,true,5900))=="VALID_FIX");
  assert(!freshMag(501,0,true,1) && !freshMag(20,10,false,5));
  assert(!freshMag(20,10,true,0) && freshMag(20,10,true,1));
}
"""
        binary=self.folder/'test'
        subprocess.run(['c++','-std=c++17','-I',folder,'-x','c++','-','-o',binary],input=harness,text=True,check=True)
        subprocess.run([binary],check=True,cwd=self.folder)
