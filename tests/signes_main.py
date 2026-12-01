"""Séquences synthétiques, sans caméra, micro ou commandes Windows réelles."""
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock
import numpy as np

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"clients"))
from signes import Signes, Commandes, signature
from editeur_signes import Editeur


def pose(types):
    p = np.zeros((21,3))
    for b,ouvert in zip((5,9,13,17),types):
        x = b*.01
        p[b],p[b+1],p[b+3] = (x,.5,0),(x,.4,0),(x,.28 if ouvert else .49,0)
    return p.tolist()


def test():
    with TemporaryDirectory() as tmp:
        path=Path(tmp)/"signes.json"
        signes=Signes(path)
        windows, micro=Mock(),Mock(return_value=True)
        c=Commandes(windows,signes,micro)
        duo=pose((1,1,0,0))
        for hand in (duo, pose((0,0,0,0)), pose((1,1,1,1)), pose((1,0,0,0))):
            for i in range(40):
                c.voir(hand,hand,i/30)
        assert not windows.mock_calls and not micro.mock_calls
        custom=pose((0,1,0,1))
        frames=[(custom,(i/100,0)) for i in range(20)]
        exemples=[signature(frames).tolist() for _ in range(10)]
        signes.save(None,"Mon signe","lecture",exemples)
        signes=Signes(path)
        assert signes.match(frames)=="Mon signe" and signes.match([(duo,(0,0))]*20) is None
        c.signes = signes
        for i in range(31):
            points = [row[:] for row in custom]
            points[0][:2] = [i*.19/30, 0]
            c.voir(points,custom,i/30)
        assert windows.keybd_event.call_count == 2
        signes.save("Mon signe","Musique","haut",exemples)
        assert Signes(path).items["Musique"]["action"]=="haut"
        e=Editeur(signes)
        e.root.withdraw()
        e.choix.current(1)
        e.charger()
        assert len(e.exemples)==10
        e.recommencer()
        for _ in range(10):
            e.capturer()
            start=e.depart
            for i in range(15):
                e.voir(custom,custom,start+i/15)
            e.voir(custom,custom,start+1.01)
        e.sauver()
        assert len(Signes(path).items["Musique"]["exemples"])==10
        e.fermer()
        signes.save("Musique",None,None,None)
        assert not Signes(path).items


def test_suivi_doigt():
    from suivi_doigt import SuiviDoigt, pose_pointage
    windows, filtre, cible = Mock(), Mock(), Mock(return_value=(100,200))
    s = SuiviDoigt(windows, cible, filtre)
    doigt, poing, paume, duo = pose((1,0,0,0)), pose((0,0,0,0)), pose((1,1,1,1)), pose((1,1,0,0))
    assert pose_pointage(doigt) and not any(pose_pointage(h) for h in (poing, paume, duo))
    for i in range(3):
        s.voir(doigt, doigt, i/30)
    assert not windows.SetCursorPos.called, "un passage de main trop bref ne doit pas bouger le pointeur"
    for i in range(3, 12):
        s.voir(doigt, doigt, i/30)
    windows.SetCursorPos.assert_called_with(100, 200)
    assert filtre.reset.call_count == 1 and s.actif
    assert s.voir([], [], 12/30) and s.actif, "une image sans main ne coupe pas le suivi"
    assert not s.voir([], [], 12/30+.3) and not s.actif, "une vraie perte le coupe"
    windows.reset_mock()
    for hand in (poing, paume, duo):
        for i in range(30):
            assert not s.voir(hand, hand, 3+i/30)
    assert not windows.SetCursorPos.called and not windows.mouse_event.called, "jamais de déplacement ni de clic hors de la pose"


def test_capture_tolerante():
    import os, tempfile
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
    os.environ.setdefault("ORIS_DATA", tempfile.mkdtemp(prefix="oris-test-"))   # le journal des refus ne va jamais dans la vraie base
    from oris_local.pont_gestes import signature_tolerante
    main_vue = (pose((1,0,0,0)), (.1,.2))
    perdue = ([], [])
    ok = [main_vue]*24 + [perdue]*3              # quelques images sans main : la répétition reste valable
    assert np.asarray(signature_tolerante(ok)).shape == (8,62)
    for mauvais in ([], [perdue]*20, [main_vue]*5 + [perdue]*20):
        try:
            signature_tolerante(mauvais)
        except ValueError as e:
            assert str(e)
        else:
            raise AssertionError("une répétition sans main suffisante doit être refusée")


def test_apercu():
    from modeles_signes import apercu
    base = signature([(pose((1,0,0,0)),(i/100,0)) for i in range(20)]).tolist()
    autre = signature([(pose((1,1,1,1)),(0,0)) for _ in range(20)]).tolist()
    res = apercu([base]*9 + [autre])
    assert np.asarray(res).shape == (8,62) and np.allclose(res, np.round(base,4)), "l'aperçu est la prise représentative, pas la prise aberrante"
    assert np.allclose(apercu([autre]), np.round(autre,4))


if __name__=="__main__":
    test()
    test_suivi_doigt()
    test_capture_tolerante()
    test_apercu()
    print("Gestes, suivi du doigt, capture, aperçu et éditeur OK")
