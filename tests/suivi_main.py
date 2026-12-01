"""Regression du suivi, sans webcam ni action Windows."""
import math
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

root = Path(__file__).resolve().parents[1]
mirror = root.parents[1] / "smart_mirror_v1" / "smart_mirror"
sys.path[:0] = [str(mirror), str(root / "clients")]
from camera.hand_tracker import HandTracker
from camera.pointing import CursorMapping
from geste_poing import Calibrage
from pointeur import Pointeur
import numpy as np


def test():
    with HandTracker() as tracker:
        assert not tracker.process(np.zeros((64, 64, 3), dtype=np.uint8)).hand_landmarks
    with TemporaryDirectory() as temp:
        path = Path(temp) / "bounds.json"
        mapping = CursorMapping(path)
        cal = Calibrage()
        cal.suivre([], True, False, mapping)
        for x,y in [(0.2,.25),(.81,.22),(.78,.8),(.21,.79)]:
            points = [(1-x,y,0)]*21
            for _ in range(3):
                cal.suivre(points, False, False, mapping)
            cal.suivre(points, True, False, mapping)
        mapping = CursorMapping(path)
        for x,y,expected in [(.19,.21,(0,0)),(.82,.81,(1,1))]:
            mapping.reset()
            assert mapping.update(x,y,1) == expected
        windows = Mock()
        windows.GetSystemMetrics.side_effect = lambda i: (1920,1080)[i]
        p = Pointeur(mapping, .15, windows)
        hand = [(0,0,0)]*21
        for b in (5,9,13,17):
            hand[b]=(b/50,.5,0)
            hand[b+1]=(b/50,.4,0)
            hand[b+3]=(b/50,.3 if b==5 else .48,0)
        hand[4]=(.8,.6,0)
        for i,angle in enumerate((0,1,2)):
            c,s = math.cos(angle),math.sin(angle)
            rotated = [(c*x-s*y,s*x+c*y,z) for x,y,z in hand]
            p.voir(hand,2+i*.03,rotated)
            assert p.geste == "Pointage"
        # Viser puis plier : même si la pointe descend, le clic doit rester sur la cible.
        target=windows.SetCursorPos.call_args
        folded=list(hand)
        folded[8]=(.65,.60,0)
        p.voir(folded,2.09,folded)
        p.voir(folded,2.16,folded)
        assert p.geste=="Clic gauche" and windows.SetCursorPos.call_args==target
        for delta,direction in [((.11,0),"gauche"),((-.11,0),"droite"),((0,.11),"bas"),((0,-.11),"haut")]:
            p.placer_fenetre=Mock(return_value=True)
            p.relacher()
            opened=list(hand)
            for base in (5,9,13,17):
                opened[base+3]=(base/50,.28,0)
            p.voir(opened,3,opened)
            moved=[(x+delta[0],y+delta[1],z) for x,y,z in opened]
            p.voir(moved,3.1,opened)
            p.voir(moved,3.2,opened)
            p.placer_fenetre.assert_called_once_with(direction)
        from placement import bounds
        assert bounds((-1920,0,0,1040),"bas")==(-1920,520,1920,520)
        p.relacher()
        windows.mouse_event.reset_mock()
        p.voir(hand,4,hand)
        hand[4]=hand[8]
        p.voir(hand,4.05,hand)
        assert p.tenu
        p.voir([],4.10)
        assert p.tenu
        p.voir([],4.25)
        assert not p.tenu
        assert [call.args[0] for call in windows.mouse_event.call_args_list] == [2,4]


if __name__ == "__main__":
    test()
    print("Suivi et calibrage OK")
