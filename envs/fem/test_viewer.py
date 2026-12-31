import json
import struct
import tempfile
import unittest
from pathlib import Path

import numpy as np
from skfem import MeshTet

from backend.agent_kit import ovfield, ovsolid


def read(path):
    data = path.read_bytes()
    n = struct.unpack_from("<I", data, 12)[0]
    doc = json.loads(data[20:20+n])
    def view(i, dtype="<f4"):
        block = doc["bufferViews"][i]
        return np.frombuffer(data, dtype, block["byteLength"]//4, 28+n+block["byteOffset"])
    return doc["asset"]["extras"]["field"], view


class Viewer(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.path = self.folder/"simulation_test.glb"
        self.mesh = MeshTet()
        self.points = self.mesh.p.T
        self.faces = ovfield.skin(self.mesh.t.T)

    def test_solid_fields_retain_actual_limits(self):
        m = self.mesh
        raw = np.zeros((m.nelements,4))
        # A barely exceeded bound can round to equality in float32.
        raw[0,1] = 100e6+0.01
        stress = np.zeros((3,3,*raw.shape))
        stress[0,0] = raw
        report = dict(material=dict(conductivity_W_mK=8., service_limit_C=35., yield_Pa=200e6),
                      safety_factor=2.)
        result = ovsolid.Result(m, 25+4*m.p[0], np.zeros_like(self.points), raw, stress, report)
        result.save(self.folder)
        stress, view = read(self.folder/"simulation_stress.glb")
        v = stress["volume"]
        self.assertGreater(v["peak"], v["limit"])
        self.assertEqual(v["violations"],1)
        self.assertLess(stress["high"],v["peak"])
        self.assertEqual(view(v["exceeded"],"<u4").sum(),1)
        self.assertAlmostEqual(view(v["principal"])[0],100.)
        self.assertTrue(np.allclose(view(v["cells"],"<u4"),m.t.T.ravel()))
        thermal, view = read(self.folder/"simulation_temperature.glb")
        self.assertEqual(thermal["volume"]["violations"],0)
        np.testing.assert_allclose(view(thermal["volume"]["vectors"]).reshape(-1,3),
                                   np.tile([-32.,0.,0.],(m.nelements,1)),atol=1e-6)

    def test_invalid_data_never_becomes_a_plausible_minimum(self):
        for value in (np.nan,np.inf):
            x = self.points[:,0].copy()
            x[0] = value
            with self.assertRaises(ValueError):
                ovfield.save(self.path,self.points,self.faces,x,"Pressure","Pa")
        with self.assertRaises(ValueError):
            ovfield.save(self.path,self.points,self.faces,self.points[:,0],"Pressure","Pa",
                         volume={"cells":[[0,1,2,100]]})
        self.assertFalse(self.path.exists())

    def test_force_phase_paths_and_tolerance(self):
        v=np.zeros_like(self.points)
        v[2]=[0,3,4]
        ovfield.arrows(self.path,self.points,[v,-v],"Reaction","N",times=[0.,.25],max_arrows=2)
        info,_=read(self.path)
        self.assertEqual(info["high"],5.)
        self.assertEqual(info["times"],[0.,.25])
        ovfield.traces(self.path,[self.points[:3]],[[1.,2.,3.]],.001,"Velocity","m/s")
        info,_=read(self.path)
        self.assertEqual((info["low"],info["high"]),(1.,3.))
        gap=ovfield.margins(self.path,self.points,self.faces,self.points[:,0],"Clearance","mm",lower=.2,upper=1.2)
        np.testing.assert_allclose(gap,np.where(self.points[:,0]==0,-.2,.2))
        with self.assertRaises(ValueError):
            ovfield.margins(self.path,self.points,self.faces,gap,"Clearance","mm",lower=2,upper=1)

    def test_realtime_stream_and_cad_cam_history(self):
        from backend.agent_kit import ovparts

        stream = ovfield.Stream(self.path, self.points, self.faces, "Temperature", "°C", metres=True, tool="ovfem")
        for step in range(4):
            stream.push(25.0 + step * 5.0 * self.points[:, 0], t=float(step), note=f"iter {step}", live=False)
        stream.finish(25.0 + 20.0 * self.points[:, 0], t=4.0, volume={"cells": self.mesh.t.T})
        info, _ = read(self.path)
        self.assertEqual(info["times"], [0.0, 1.0, 2.0, 3.0, 4.0])
        self.assertEqual(info["volume"]["frame"], 4)
        self.assertAlmostEqual(info["volume"]["peak"], 45.0, places=4)

        cad = self.folder / "cad.glb"
        ovparts.mesh_glb(cad, [{"name": "Stock", "points": self.points, "triangles": self.faces, "color": (0.6, 0.65, 0.7)}])
        first = ovparts.snapshot(cad, "Raw billet")
        dup = ovparts.snapshot(cad, "Raw billet")
        self.assertEqual(first["file"], dup["file"])
        ovparts.mesh_glb(cad, [{"name": "Machined", "points": self.points * 0.9, "triangles": self.faces, "color": (0.4, 0.6, 0.8)}])
        ovparts.snapshot(cad, "Finished bore")
        entries = json.loads((self.folder / "history" / "cad" / "index.json").read_text(encoding="utf-8"))
        self.assertEqual([e["label"] for e in entries], ["Raw billet", "Finished bore"])
        self.assertTrue(all((self.folder / e["file"]).is_file() for e in entries))
