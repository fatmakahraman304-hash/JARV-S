"""Real FFmpeg smoke acceptance with generated media, no model or account."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from integrations.workspace.engine.store import Store
from integrations.workspace.engine.runtime import Runtime
from integrations.workspace.engine.media import render_media, probe


@unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), 'requires FFmpeg and FFprobe')
class RealMedia(unittest.TestCase):
    def test_real_video_audio_cover_and_short_are_generated_and_decodable(self):
        with tempfile.TemporaryDirectory() as directory:
            store=Store(directory);runtime=Runtime(store)
            output=store.root/'outputs';output.mkdir()
            commands=[['-f','lavfi','-i','color=c=blue:s=160x90:r=24:d=0.5','-c:v','libx264','-pix_fmt','yuv420p',str(output/'clip.mp4')],
                      ['-f','lavfi','-i','sine=frequency=440:duration=0.5','-c:a','pcm_s16le',str(output/'tone.wav')]]
            for arguments in commands:
                result=subprocess.run(['ffmpeg','-hide_banner','-loglevel','error','-y']+arguments,capture_output=True,text=True,timeout=30)
                self.assertEqual(result.returncode,0,result.stderr)
            job={'id':store.create_job('render',{})}
            result=render_media(runtime,job,['clip.mp4'],['tone.wav'],2,True)
            self.assertEqual(result['quality_check'],'passed')
            self.assertEqual(len(result['artifacts']),3)
            for name in result['artifacts']:
                path=output/name
                self.assertGreater(path.stat().st_size,0)
                decoded=subprocess.run(['ffmpeg','-v','error','-i',str(path),'-f','null','-'],capture_output=True,text=True,timeout=30)
                self.assertEqual(decoded.returncode,0,decoded.stderr)
                info=probe(path)
                if name.endswith('-final.mp4'):
                    self.assertLess(abs(float(info['format']['duration'])-2),.2)
                    self.assertTrue(any(s['codec_type']=='audio' for s in info['streams']))
                if name.endswith('-short.mp4'):
                    video=next(s for s in info['streams'] if s['codec_type']=='video')
                    self.assertEqual((video['width'],video['height']),(720,1280))
