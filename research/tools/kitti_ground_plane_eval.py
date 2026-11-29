import sys, numpy as np
gt = {l.split()[0]: np.array(l.split()[1:], float).reshape(3, 4) for l in open(sys.argv[1])}
for sub in sys.argv[2:]:
    n2 = n05 = 0; et3 = []; etxy = []
    for l in open(sub):
        t = l.split(); u = np.array(t[3:], float).reshape(3, 4); g = gt[t[0]]
        dxy = np.linalg.norm(u[:2, 3] - g[:2, 3]); dz = abs(u[2, 3] - g[2, 3])
        yaw = lambda m: np.degrees(np.arctan2(m[1, 0], m[0, 0]))
        dyaw = abs((yaw(u) - yaw(g) + 180) % 360 - 180)
        n2 += dxy < 2 and dyaw < 5; n05 += dxy < 0.5 and dyaw < 5; etxy.append(dxy)
    print(f"{sub.split('/')[-1]:28s} ground-plane: within 2 m/5deg {n2}/{len(gt)}, within 0.5 m/5deg {n05}/{len(gt)}, "
          f"median xy err {np.median(etxy):.2f} m")
