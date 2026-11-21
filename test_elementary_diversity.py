import sys
import unittest
import tempfile
from pathlib import Path
from PIL import Image,ImageChops,ImageStat,ImageDraw
from montage import elementary_layouts as lib

TEXT = '''10 ПРИЗНАКОВ, ЧТО ТЫ БЕДНЕЕ, ЧЕМ КАЖЕШЬСЯ
1. Доход растёт, денег нет.
2. Покупаешь ради статуса.
3. Не считаешь расходы.
4. Живёшь на кредитку.
5. Больше доход — больше траты.
6. Нет финансовой подушки.
7. Путаешь «хочу» и «могу».
8. Копишь по остаточному принципу.
9. Боишься потерять работу.
10. Ждёшь спасения от новой зарплаты.
БОЛЬШОЙ ДОХОД ≠ БОГАТСТВО
Подпишись, если хочешь научиться управлять деньгами.'''
LONG = '''КАК ЧИТАТЬ ЛЮДЕЙ: 
1. Статус – по обуви.
2. Дисциплина – по состоянию ногтей
3. Воспитание и среда – по тому, как человек сидит
4. Намерения – по взгляду
5. Характер – потому как человек смеётся
6. Уверенность – по походке
7. Верность – по тому, куда направлен взгляд
8. Интеллект – по тому, как человек слушает
9. Зрелость – по тому, как он спорит
10. Уважение – по отношению к тем, кто ничем не может ему помочь
Подробности в описании. Подписывайся.'''
class DiversificationTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory()
  self.d=Path(self.temp.name)
  self.image=self.d/'bg.jpg'
  bg=Image.new('RGB',(500,850),(85,115,105))
  draw=ImageDraw.Draw(bg)
  draw.ellipse((50,50,450,450),fill=(160,126,78))
  bg.save(self.image)
 def tearDown(self):self.temp.cleanup()
 def test_unique_families(self):
   plans=[lib.design_plan(i,'job-123') for i in range(10)]
   self.assertEqual(len({p['family'] for p in plans}),10)
   self.assertEqual(len({p['palette_name'] for p in plans}),10)
   self.assertNotEqual(lib.design_plan(0,'job-123')['family'], lib.design_plan(0,'job-456')['family'])
 def test_seed_is_reproducible_and_new_seed_changes_the_set(self):
   first=[lib.design_plan(i,'repeatable') for i in range(10)]
   repeated=[lib.design_plan(i,'repeatable') for i in range(10)]
   fresh=[lib.design_plan(i,'fresh-run') for i in range(10)]
   self.assertEqual(first,repeated)
   self.assertNotEqual([(p['family'],p['palette_name']) for p in first],
                       [(p['family'],p['palette_name']) for p in fresh])
 def test_text_partition_is_lossless_and_layout_boxes_do_not_overlap(self):
   title,items,cta=lib._rgb_text(TEXT)
   self.assertEqual(title+'\n'+'\n'.join(items)+'\n'+cta,TEXT)
   for family in lib.FAMILIES:
    title_box,body_boxes=lib._rects(family,1460 if cta else 1555,17,True)
    boxes=([title_box] if title else [])+body_boxes+([(82,1475,910,90)] if cta else [])
    for i,a in enumerate(boxes):
     ax,ay,aw,ah=a
     for b in boxes[i+1:]:
      bx,by,bw,bh=b
      self.assertTrue(ax+aw<=bx or bx+bw<=ax or ay+ah<=by or by+bh<=ay,
                      '%s boxes overlap: %r and %r' % (family,a,b))
 def test_long_headline_wraps_only_at_word_boundaries(self):
  title,_,_ = lib._rgb_text(TEXT)
  draw=ImageDraw.Draw(Image.new('RGB',(1080,1920)))
  for seed in ('edv2-acceptance-run-01-362af98','edv2-acceptance-run-02-362af98'):
   for index in range(10):
    plan=lib.design_plan(index,seed)
    title_box,_=lib._rects(plan['family'],1460,plan['geometry_jitter'],plan['layout_flip'])
    _,_,width,height=title_box
    _,lines,_=lib._fit(draw,title,plan['typography']['title'],width-64,height-56,
                       60 if width<400 else 76,29,split_long_words=False)
    self.assertEqual(' '.join(' '.join(lines).split()),title)
 def test_narrow_serif_headline_checks_intermediate_font_sizes(self):
  draw=ImageDraw.Draw(Image.new('RGB',(1080,1920)))
  title='ТЕСТ: НАСКОЛЬКО ЛЕГКО У ТЕБЯ ЗАБРАТЬ ДЕНЬГИ?'
  font,lines,_=lib._fit(draw,title,'serif',202,1079,60,24,split_long_words=False)
  self.assertEqual(font.size,28)
  self.assertEqual(' '.join(lines),title)
 def test_render_all_short(self):
  thumbs=[]
  for i in range(10):
   out=self.d/f'{i}.jpg'
   lib.render_diverse_card(self.image,TEXT,out,variant_index=i,style_seed='job-123')
   with Image.open(out) as im:
    self.assertEqual(im.size,(1080,1920))
    thumbs.append(im.resize((54,96)).copy())
  diffs=[sum(ImageStat.Stat(ImageChops.difference(thumbs[i],thumbs[j])).mean)/3 for i in range(10) for j in range(i+1,10)]
  self.assertGreater(min(diffs),12)
 def test_render_all_long(self):
  for i in range(10):
   lib.render_diverse_card(self.image,LONG,self.d/f'l{i}.jpg',variant_index=i,style_seed='job-123')
 def test_cta_and_typographic_input_preserved(self):
  title, body, cta = lib._rgb_text(TEXT)
  self.assertEqual(title, "10 ПРИЗНАКОВ, ЧТО ТЫ БЕДНЕЕ, ЧЕМ КАЖЕШЬСЯ")
  self.assertEqual(len(body), 11)
  self.assertTrue(cta.startswith("Подпишись"))
if __name__=='__main__':unittest.main()
