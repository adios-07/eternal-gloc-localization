# References — grounding the methods in the literature

*One entry per technique the final pipelines and the validation work use.
Each starts with what we did (with the experiment-log entry), then the
papers that establish, support or contrast with it. Compiled 2026-09-18
from two research passes plus a manual check; entries the passes proposed
that turned out to be misattributed or off-topic were replaced with the
canonical sources. All 27 DOIs and 7 arXiv ids were resolved against
Crossref / arXiv on 2026-09-18; the five entries without either (Kuglin75,
Low04, Stachniss05, Kohavi95, Levinson10, Dosovitskiy17) are well-known
but were not machine-checked. Citation keys in brackets are for the write-up.*

---

## A. Search and selection

### A1. Bird's-eye-view occupancy correlation over all headings, by FFT (H7; `search_topk`)
- what we did: the scan and the map become 0.25 m occupancy grids per height band; for each of 120 headings the rotated scan grid is cross-correlated with the demeaned map grid via real FFTs, and the five band surfaces are summed with weights.
- [Olson09] E. Olson, "Real-time correlative scan matching", *IEEE ICRA* 2009, pp. 4387–4393. doi:10.1109/ROBOT.2009.5152375 — grounds: exhaustive correlative search over (x, y, θ) of a rasterised scan against a map; our search is the FFT form of it.
- [Hess16] W. Hess, D. Kohler, H. Rapp, D. Andor, "Real-time loop closure in 2D LIDAR SLAM", *IEEE ICRA* 2016, pp. 1271–1278. doi:10.1109/ICRA.2016.7487258 — grounds: global correlative matching against a large map with precomputed grids; the branch-and-bound bound is what a coarse pass needs to stay exact (see A5).
- [Reddy96] B. S. Reddy, B. N. Chatterji, "An FFT-based technique for translation, rotation, and scale-invariant image registration", *IEEE Trans. Image Processing* 5(8), 1996, pp. 1266–1271. doi:10.1109/83.506761 — grounds: correlation of a whole template against a whole image in the Fourier domain; [Kuglin75] C. D. Kuglin, D. C. Hines, "The phase correlation image alignment method", *Proc. IEEE Int. Conf. Cybernetics and Society* 1975, is the original phase-correlation idea.

### A2. Height bands and the z-frame fix (H24; profile bands, `--band-z-shift`)
- what we did: five height slabs, each its own BEV, summed with weights; the scan is lifted by the measured sensor height before slicing so sensor-frame z and map-frame bands agree (the stock baseline's 1 m error).
- [Triebel06] R. Triebel, P. Pfaff, W. Burgard, "Multi-level surface maps for outdoor terrain mapping and loop closing", *IEEE/RSJ IROS* 2006. doi:10.1109/IROS.2006.282632 — grounds: representing 3-D structure as several 2-D height layers.
- [Kim18] G. Kim, A. Kim, "Scan Context: Egocentric spatial descriptor for place recognition within 3D point cloud map", *IEEE/RSJ IROS* 2018. doi:10.1109/IROS.2018.8593953 — grounds: height-encoded BEV descriptors for lidar place recognition; also the standard example of retrieval followed by ICP verification (A4).
- [Hornung13] A. Hornung, K. M. Wurm, M. Bennewitz, C. Stachniss, W. Burgard, "OctoMap: an efficient probabilistic 3D mapping framework based on octrees", *Autonomous Robots* 34, 2013. doi:10.1007/s10514-012-9321-0 — grounds: occupancy representation of the prior map.

### A3. Non-maximum suppression and top-K hypotheses (H20; `nms_peaks`, K = 3)
- what we did: the K best cells of the correlation surface kept at least 2.5 m apart, each refined; K = 3 from the stress suite.
- [Neubeck06] A. Neubeck, L. Van Gool, "Efficient non-maximum suppression", *ICPR* 2006. doi:10.1109/ICPR.2006.479 — grounds: greedy NMS over a score surface.
- [Olson09] (see A1) — grounds: multi-modal correlative matching keeps several peaks of the cost surface rather than the single argmax.

### A4. Selection by blending the search score with the refinement fitness (H5, H19; `fft_pct + λ·fitness`)
- what we did: candidates are ranked by `fft_pct + 0.3·fitness`; fitness alone fails as a ranker (H3), the blend fixes the one dev alias and recovers +5 scenarios under damage.
- [Rusu09] R. B. Rusu, N. Blodow, M. Beetz, "Fast Point Feature Histograms (FPFH) for 3D registration", *IEEE ICRA* 2009. doi:10.1109/ROBOT.2009.5152473 — grounds: coarse alignment hypotheses verified by a local registration score (SAC-IA + ICP) — the retrieve-then-verify pattern.
- [Kim18] (see A2) — grounds: retrieval candidates re-ranked by ICP fitness.
- [Dube17] R. Dubé, D. Dugas, E. Stumm, J. Nieto, R. Siegwart, C. Cadena, "SegMatch: Segment based place recognition in 3D point clouds", *IEEE ICRA* 2017. doi:10.1109/ICRA.2017.7989618 — grounds: geometric verification of place-recognition candidates before acceptance.

### A5. Coarse-to-fine search and why it is not exact under damage (H26, H33; `search_coarse_to_fine`)
- what we did: a 1 m coarse correlation over all headings, exact 0.25 m re-scoring of the strongest coarse candidates; byte-identical on clean dev, but drops far-clipped scans whose true peak is weak at 1 m — removed from the final command.
- [Hess16] (see A1) — grounds: a coarse-to-fine correlative search stays exact only with a proper upper bound (branch-and-bound); a plain coarse max is not such a bound — the mechanism behind our H33 finding.
- [Olson09] (see A1) — grounds: multi-resolution correlative matching with a bounding low-resolution table.

### A6. Perceptual aliasing in self-similar environments (H0 diagnosis, H35)
- what we did: the stock baseline's one dev miss is a bay 110 m down the aisle scoring 0.5 % above the truth; the map's BEV autocorrelation shows 22.2 m / 10.2 m periods; synthetic renders alias at rack-pitch multiples.
- [Cummins08] M. Cummins, P. Newman, "FAB-MAP: Probabilistic localization and mapping in the space of appearance", *Int. J. Robotics Research* 27(6), 2008. doi:10.1177/0278364908090961 — grounds: the formal treatment of perceptual aliasing in place recognition.
- [Lowry16] S. Lowry, N. Sünderhauf, P. Newman, J. J. Leonard, D. Cox, P. Corke, M. J. Milford, "Visual Place Recognition: A Survey", *IEEE Trans. Robotics* 32(1), 2016. doi:10.1109/TRO.2015.2496823 — grounds: aliasing and verification in repetitive environments.
- [Beinschob15] P. Beinschob, C. Reinke, "Graph SLAM based mapping for AGV localization in large-scale warehouses", *IEEE ICCP* 2015. doi:10.1109/ICCP.2015.7312637 — grounds: lidar localisation in repetitive rack layouts.

### A7. Multi-hypothesis / hedged output and calibrated confidence (H1, H36-B)
- what we did: the scorer pays for weight on a correct second hypothesis; every gate we tried fires more often on correct scans than on misses (best rule −0.8), so a single hypothesis is submitted.
- [Fox99] D. Fox, W. Burgard, S. Thrun, "Markov localization for mobile robots in dynamic environments", *J. Artificial Intelligence Research* 11, 1999. doi:10.1613/jair.616 — grounds: multi-modal position belief as the principled form of hedging.
- [Dellaert99] F. Dellaert, D. Fox, W. Burgard, S. Thrun, "Monte Carlo localization for mobile robots", *IEEE ICRA* 1999. doi:10.1109/ROBOT.1999.772544 — grounds: same, with particles.
- [Guo17] C. Guo, G. Pleiss, Y. Sun, K. Q. Weinberger, "On calibration of modern neural networks", *ICML* 2017. arXiv:1706.04599 — grounds: hedging needs a calibrated confidence; our blend score is not one (H36-B).

### A8. Deriving map facts from the point cloud (H26; `tools/map_precompute.py`)
- what we did: floor/ceiling planes by RANSAC, height bands from z-histogram troughs, band weights from the spatial coefficient of variation of occupancy, repetition periods from the BEV autocorrelation, a 20 m distinctiveness grid.
- [Fischler81] M. A. Fischler, R. C. Bolles, "Random sample consensus: a paradigm for model fitting with applications to image analysis and automated cartography", *Comm. ACM* 24(6), 1981. doi:10.1145/358669.358692 — grounds: the floor/ceiling plane fits.
- [Stachniss05] C. Stachniss, G. Grisetti, W. Burgard, "Information gain-based exploration using Rao-Blackwellized particle filters", *RSS* 2005 — grounds: spatial information content of an occupancy map as a usable quantity (our block-CV weights are a cheap proxy).
- [Kuglin75] / [Reddy96] (see A1) — grounds: autocorrelation of the BEV to read structural periods.

### A9. Degraded-scan robustness testing (H16–H22, H29, H34; `tools/degrade_scan.py`)
- what we did: removal-only degradations over the real 32 × 1800 beam grid (dropout, sector occlusion, ring/azimuth decimation, range clipping) plus additive range noise, ground truth unchanged; a ten-test stress suite tunes K and λ.
- [Kong23] L. Kong, Y. Liu, X. Li, R. Chen, W. Zhang, J. Ren, L. Pan, K. Chen, Z. Liu, "Robo3D: Towards Robust and Reliable 3D Perception against Corruptions", *ICCV* 2023. arXiv:2303.17597 — grounds: a systematic corruption taxonomy for lidar (fog, snow, dropout, beam loss, motion) as a robustness benchmark.
- [Hahner21] M. Hahner, C. Sakaridis, D. Dai, L. Van Gool, "Fog simulation on real LiDAR point clouds for 3D object detection in adverse weather", *ICCV* 2021. arXiv:2108.05249 — grounds: physically motivated range clipping / dropout of real scans, GT preserved (our far-clip and dropout modes).
- [Hahner22] M. Hahner, C. Sakaridis, M. Bijelic, F. Heide, F. Yu, D. Dai, L. Van Gool, "LiDAR snowfall simulation for robust 3D object detection", *CVPR* 2022. arXiv:2203.15118 — grounds: augmenting real scans rather than synthesising them.

### A10. Synthetic lidar from a point-cloud map and the domain gap (H6, H35; `tools/synth_raycast.py`)
- what we did: surfel splats on the map, ray-cast with the dev sensor model; validated as harder than real (aliasing) — used as a conservative generalisation probe, never as tuning data.
- [Pfister00] H. Pfister, M. Zwicker, J. van Baar, M. Gross, "Surfels: surface elements as rendering primitives", *SIGGRAPH* 2000. doi:10.1145/344779.344936 — grounds: surfel representation of a point cloud for rendering.
- [Manivasagam20] S. Manivasagam, S. Wang, K. Wong, W. Zeng, M. Sazanovich, S. Tan, B. Yang, W.-C. Ma, R. Urtasun, "LiDARsim: Realistic LiDAR simulation by leveraging the real world", *CVPR* 2020. arXiv:2006.09348 — grounds: ray casting real-world surfel maps to synthesise lidar sweeps — the design of our v2 renderer.
- [Wu19] B. Wu, X. Zhou, S. Zhao, X. Yue, K. Keutzer, "SqueezeSegV2: Improved model structure and unsupervised domain adaptation for road-object segmentation from a LiDAR point cloud", *IEEE ICRA* 2019. arXiv:1809.08495 — grounds: the synthetic-to-real gap for lidar is real and asymmetric; [Dosovitskiy17] A. Dosovitskiy et al., "CARLA: An open urban driving simulator", *CoRL* 2017, for simulator-generated lidar generally.

### A11. Validation protocol: leave-one-out, split-half, byte-identity (H12, H14, H25)
- what we did: the map-frame offset is fitted leave-one-scan-out and configurations are compared by paired 20/20 split-half wins (bar 550/600); every speed change must reproduce the previous submission byte for byte.
- [Kohavi95] R. Kohavi, "A study of cross-validation and bootstrap for accuracy estimation and model selection", *IJCAI* 1995 — grounds: cross-validation for selection on small samples.
- [Arlot10] S. Arlot, A. Celisse, "A survey of cross-validation procedures for model selection", *Statistics Surveys* 4, 2010. doi:10.1214/09-SS054 — grounds: same, with the leave-one-out / split variants.

---

## B. Refinement, calibration, compute

### B1. Point-to-plane ICP (H8; `refine_pose`, the p2plane fallback)
- what we did: open3d point-to-plane ICP, map normals from 10 neighbours, 30 iterations, 25 m crop.
- [Besl92] P. J. Besl, N. D. McKay, "A method for registration of 3-D shapes", *IEEE TPAMI* 14(2), 1992. doi:10.1109/34.121791 — grounds: ICP.
- [Chen92] Y. Chen, G. Medioni, "Object modelling by registration of multiple range images", *Image and Vision Computing* 10(3), 1992. doi:10.1016/0262-8856(92)90066-C — grounds: the point-to-plane metric.
- [Low04] K.-L. Low, "Linear least-squares optimization for point-to-plane ICP surface registration", *TR04-004, UNC Chapel Hill*, 2004 — grounds: the linearised solve open3d uses.

### B2. Generalized ICP and the covariance model (H14, H25; `refine_pose_gicp`)
- what we did: raw KNN-10 covariances on both clouds, open3d `registration_generalized_icp`; the plane model (`R diag(ε,1,1) Rᵀ`) scored higher raw but worse after bias correction; ε is inert on raw covariances.
- [Segal09] A. Segal, D. Haehnel, S. Thrun, "Generalized-ICP", *Robotics: Science and Systems* 2009. doi:10.15607/RSS.2009.V.021 — grounds: plane-to-plane registration with per-point covariances.
- [Zhou18] Q.-Y. Zhou, J. Park, V. Koltun, "Open3D: A modern library for 3D data processing", arXiv:1801.09847, 2018 — grounds: the implementation whose covariance handling we measured.

### B3. Robust kernels in ICP and why they do not transfer to GICP (H9, H25)
- what we did: Geman–McClure (k = 0.02 m) on point-to-plane replaces the hard correspondence cut (+0.005 dev, survives damage); every kernel on GICP's Mahalanobis-scaled residual produced gross misses.
- [Zhang22] J. Zhang, Y. Yao, B. Deng, "Fast and robust iterative closest point", *IEEE TPAMI* 44(7), 2022. doi:10.1109/TPAMI.2021.3054619 — grounds: robust (Welsch/GM-type) kernels in point-to-plane ICP.
- [MacTavish15] K. MacTavish, T. D. Barfoot, "At all costs: A comparison of robust cost functions for camera correspondence outliers", *CRV* 2015. doi:10.1109/CRV.2015.52 — grounds: Geman–McClure among the robust costs, and the scale sensitivity we hit.
- [Segal09] (see B2) — grounds: GICP's residual is already covariance-weighted, so a metric-scaled kernel double-counts.

### B4. Coarse-to-fine correspondence windows (H25, H26; `--match-dist-m 0.3,0.1`)
- what we did: a 0.3 m window to reach the basin from a 0.25 m-quantised search peak, then 0.1 m to settle; a single 0.1 m window parks GICP at its start on 3–4 dev scans.
- [Rusinkiewicz01] S. Rusinkiewicz, M. Levoy, "Efficient variants of the ICP algorithm", *3DIM* 2001. doi:10.1109/IM.2001.924423 — grounds: correspondence rejection by distance as a convergence/basin trade-off.
- [Besl92] (see B1) — grounds: the convergence basin of ICP depends on the initial offset relative to the correspondence range.

### B5. Normals from k nearest neighbours (H14; `--normal-max-nn 10`)
- what we did: PCA normals from 10 neighbours; 30 or 100 neighbours give worse bias-corrected error; the radius parameter never binds.
- [Hoppe92] H. Hoppe, T. DeRose, T. Duchamp, J. McDonald, W. Stuetzle, "Surface reconstruction from unorganized points", *SIGGRAPH* 1992. doi:10.1145/133994.134011 — grounds: local-PCA normals and the neighbourhood-size trade-off.

### B6. Symmetric ICP — tried, not adopted (H11)
- [Rusinkiewicz19] S. Rusinkiewicz, "A symmetric objective function for ICP", *ACM Trans. Graphics* 38(4), 2019. doi:10.1145/3306346.3323037 — grounds: the objective we implemented; measured below point-to-plane + GM here (99.8847 vs 99.8867).

### B7. Voxel down-sampling before registration — measured, not adopted (H14, H25)
- what we did: 0.06/0.12 m voxels raise the raw dev score but lower the bias-corrected accuracy (bias absorption) and fail the split-half bar.
- [Rusinkiewicz01] (see B4) — grounds: sampling strategies for ICP and their effect on convergence and accuracy.

### B8. Precomputed, cached, memory-mapped map data (H27, H30, H31)
- what we did: whole-map normals/covariances once per map (md5-keyed, float32-packed), the shifted map as a memory-mapped array shared by all workers, a 5 m bucket crop index.
- [Bentley75] J. L. Bentley, "Multidimensional binary search trees used for associative searching", *Comm. ACM* 18(9), 1975. doi:10.1145/361002.361007 — grounds: the k-d tree behind nearest-neighbour queries (open3d/scipy).
- NumPy, `numpy.memmap` reference documentation — grounds: file-backed arrays whose pages are shared between processes.

### B9. Sensor self-calibration from scan-to-map residuals (H36; `tools/sensor_selfcal.py`, `submit.py`)
- what we did: with the map as the reference surface, the signed along-ray gap of each return to the local map plane, pooled over ≤ 200 confident scans, gives the lidar's range bias without ground truth; a corrected second pass recovers a +30 mm bias to within 2 mm.
- [Levinson10] J. Levinson, S. Thrun, "Unsupervised calibration for multi-beam lasers", *Int. Symp. Experimental Robotics (ISER)* 2010 — grounds: per-beam range/intrinsic calibration from the consistency of returns with a map, no targets or ground truth.
- [Glennie10] C. Glennie, D. D. Lichti, "Static calibration and analysis of the Velodyne HDL-64E S2 for high accuracy mobile scanning", *Remote Sensing* 2(6), 2010. doi:10.3390/rs2061610 — grounds: range bias as a per-sensor systematic that planar references expose.

### B10. Floor-plane fitting, gravity alignment, rig extrinsics (H26, H30)
- what we did: per-scan floor plane (lowest dense slab, two least-squares refits) → sensor height; scan rotated so `gravity_in_base` is −z; `T_base_lidar` applied so the output is the base pose.
- [Fischler81] (see A8) — grounds: robust plane fitting.
- [Hoppe92] (see B5) — grounds: least-squares plane by PCA.

### B11. Map-frame vs ground-truth offset; bias-corrected comparison (H12, H14, H25)
- what we did: a +3 mm constant x offset on every dev scan, fitted leave-one-out and used only for dev-map runs; refiners are compared after removing it, because some (voxel, plane-GICP) absorb it and look better raw.
- [Kohavi95], [Arlot10] (see A11) — grounds: leave-one-out estimation of a nuisance constant.

### B12. Compute: exact pruning and Fourier-domain batching (H27, H28)
- what we did: a candidate whose ceiling `fft_pct + λ·1` cannot beat the best blend is never refined (exact, 153–160/160 skipped); the five band products are summed in the Fourier domain before one inverse FFT; threads pinned to one per worker.
- [Hess16] (see A1) — grounds: bound-based pruning of hypotheses (branch-and-bound) as the exact form of "skip what cannot win".
- [Reddy96] (see A1) — grounds: linearity of the inverse transform, which makes the batched sum identical.

---

## Citation keys

Arlot10 · Beinschob15 · Bentley75 · Besl92 · Chen92 · Cummins08 · Dellaert99 · Dosovitskiy17 · Dube17 · Fischler81 · Fox99 · Glennie10 · Guo17 · Hahner21 · Hahner22 · Hess16 · Hoppe92 · Hornung13 · Kim18 · Kohavi95 · Kong23 · Kuglin75 · Levinson10 · Low04 · Lowry16 · MacTavish15 · Manivasagam20 · Neubeck06 · Olson09 · Pfister00 · Reddy96 · Rusinkiewicz01 · Rusinkiewicz19 · Rusu09 · Segal09 · Stachniss05 · Triebel06 · Wu19 · Zhang22 · Zhou18

*Not grounded in prior work (our own measured contributions): the exact
blend `fft_pct + λ·fitness` with λ from a degradation stress suite; the
block-CV band weighting; lazy-K as stated; the along-ray-to-plane pooled
range-bias estimator with iterated correction.*
