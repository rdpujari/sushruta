# Run from website/ with blender -b -P tools/render.py -- floor or mark
import bpy as b, bmesh, sys, os, math
from mathutils import Vector
b.ops.wm.read_factory_settings(use_empty=True)
sc=b.context.scene
sc.render.engine='CYCLES'
sc.cycles.samples=22
sc.cycles.use_denoising=False
sc.cycles.max_bounces=4
sc.render.film_transparent=True
sc.render.resolution_percentage=100
sc.world=b.data.worlds.new('Studio'); sc.world.color=(.38,.49,.59)
sc.view_settings.view_transform='AgX'
sc.view_settings.look='AgX - Medium High Contrast'
def paint(ob,color,metal=0,rough=.32):
 m=b.data.materials.new('Enamel');m.use_nodes=True
 bs=m.node_tree.nodes.get('Principled BSDF')
 bs.inputs['Base Color'].default_value=(*color,1)
 bs.inputs['Metallic'].default_value=metal
 bs.inputs['Roughness'].default_value=rough
 ob.data.materials.append(m)
def point(ob,target):ob.rotation_euler=(Vector(target)-ob.location).to_track_quat('-Z','Y').to_euler()
def lamp(loc,target,power,size,rgb):
 b.ops.object.light_add(type='AREA',location=loc);l=b.context.object;l.data.energy=power;l.data.size=size;l.data.color=rgb;point(l,target)
def camera(loc,target,width):
 b.ops.object.camera_add(location=loc);c=sc.camera=b.context.object;c.data.type='ORTHO';c.data.ortho_scale=width;point(c,target)
def render(w,h,name):
 sc.render.resolution_x=w;sc.render.resolution_y=h;sc.render.filepath=os.path.abspath(name+'.png')
 b.ops.render.render(write_still=True)
if sys.argv[-1]=='floor':
 b.ops.import_scene.gltf(filepath=os.path.abspath('3d/hospital.glb'))
 o=b.context.object
 o.rotation_mode='XYZ'
 o.rotation_euler[0]=-math.pi/2
 o.location=(8,6.5,1.4914)
 b.ops.object.transform_apply(location=True,rotation=True,scale=True)
 mesh=bmesh.new();mesh.from_mesh(o.data)
 bmesh.ops.bisect_plane(mesh,geom=list(mesh.verts)+list(mesh.edges)+list(mesh.faces),plane_co=(0,0,1.4),plane_no=(0,0,1),clear_outer=True,dist=.0001)
 mesh.to_mesh(o.data);mesh.free()
 for m in o.data.materials:
  if m.name in ['Material.002','Material.004','Material.006','Material.003']:
   m.use_nodes=True;bs=m.node_tree.nodes.get('Principled BSDF')
   bs.inputs['Base Color'].default_value=(*{'Material.002':(.29,.49,.48),'Material.003':(.15,.43,.38)}.get(m.name,(.83,.88,.84)),1)
   bs.inputs['Metallic'].default_value=.06
 b.ops.mesh.primitive_cube_add(location=(8,6.5,-.27),scale=(8.07,6.57,.25))
 base=b.context.object;b.ops.object.transform_apply(scale=True);paint(base,(.035,.13,.14),.32)
 mod=base.modifiers.new('Edge','BEVEL');mod.width=.07;mod.segments=3
 center=(8,6.5,.4)
 lamp((-2,-3,17),center,4100,9,(1,.9,.77));lamp((18,10,14),center,2700,8,(.62,.92,1));lamp((5,18,8),center,1600,6,(.75,1,.97))
 camera((-4,-14,21),center,21.6)
 render(1680,1176,'floor')
else:
 root=b.data.objects.new('Route',None);sc.collection.objects.link(root)
 # Milled ribbon with raised waypoint
 from mathutils.geometry import tessellate_polygon
 c=b.data.curves.new('Route','CURVE');c.dimensions='2D';c.fill_mode='BOTH';c.extrude=.18;c.bevel_depth=.036;c.bevel_resolution=4
 for shape in [[(.65,1.78),(.1,2.0),(-1.85,1.03),(-1.85,0),(-.39,-.68),(-1.98,-1.47),(-.31,-2.14),(1.85,-1.1),(1.85,.30),(0,1.18),(-1.45,.49),(-1.45,.79),(.1,1.57),(.27,1.5)], [(-1.0,-1.42),(1.46,-.22),(1.46,-.87),(-.33,-1.72)], [(-1.23,.15),(0,.75),(1.15,.20),(.04,-.46)]]:
  spline=c.splines.new('POLY');spline.points.add(len(shape)-1);spline.use_cyclic_u=True
  for pt,(x,y) in zip(spline.points,shape):pt.co=(x,y,0,1)
 o=b.data.objects.new('S',c);sc.collection.objects.link(o);o.parent=root;paint(o,(.045,.65,.46),.42,.27)
 b.ops.mesh.primitive_uv_sphere_add(segments=48,ring_count=32,radius=.387,location=(1.34,1.67,.04))
 o=b.context.object;o.parent=root;b.ops.object.shade_smooth();paint(o,(.92,.54,.11),.68,.22)
 lamp((-3,4,5),(0,0,0),580,4,(1,.97,.86));lamp((4,-1,2),(0,0,0),400,3,(.45,.82,1));lamp((0,3,-3),(0,0,0),670,2,(.6,1,.9))
 camera((0,0,9),(0,0,0),4.94)
 sc.cycles.samples=12
 sc.render.use_persistent_data=True
 for i in range(41):
  t=i/40;f=(1-t)**3
  root.rotation_euler=(.16+.5*f,-.26+2.9*f, .2*f)
  render(460,460,'frames/%03d'%i)
