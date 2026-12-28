# Python 装饰器与生成器

## 装饰器的本质

装饰器是一个接收函数并返回新函数的可调用对象。@decorator 只是语法糖，等价于 func = decorator(func)。装饰器在函数定义时执行一次，而不是每次调用时执行，因此适合做注册、缓存和日志这类切面逻辑。

```python
import functools

def timer(func):
    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        start = time.perf_counter()
        result = func(*args, **kwargs)
        print(f"{func.__name__} 耗时 {time.perf_counter() - start:.3f}s")
        return result
    return wrapper
```

包装函数必须用 functools.wraps 保留原函数的名称和文档字符串，否则被装饰后的函数会丢失 __name__ 和 __doc__，调试和框架自动注册都会出问题。

## 带参数的装饰器

带参数的装饰器需要多一层嵌套：最外层接收参数并返回真正的装饰器，中间层接收函数并返回包装函数。执行顺序是装饰器参数先求值，然后装饰，最后调用。多个装饰器叠加时，离函数最近的先包装，调用时从外向内依次进入，返回时顺序相反。

## 生成器的惰性求值

生成器函数用 yield 返回值，调用它不会执行函数体，只会得到一个生成器对象。每次 next 才会执行到下一个 yield 并暂停，函数内的局部变量和指令指针被保存在栈帧里。这让生成器可以用近似自然的方式写出无限序列和流水线，而列表推导必须一次性把全部结果放进内存。

## yield 与协程

yield 除了产出值，还能作为表达式接收 send 传入的值，这构成了早期的协程模型。yield from 把委托给另一个生成器，省掉手写循环转发。Python 3.5 之后 async/await 成为正式的协程语法，生成器与协程在底层共用栈帧挂起机制，但语义已经分开。

## 常见陷阱

在生成器内部修改被迭代的列表会引发 RuntimeError，因为列表在迭代过程中尺寸变化。生成器只能被消费一次，遍历过一遍后就是空的，需要重复使用时应改写成返回列表或每次重新创建。生成器里的异常在迭代时才抛出，定义阶段不会暴露任何错误，所以调试时要注意堆栈位置。

## 上下文管理器与生成器结合

用 contextlib.contextmanager 装饰一个生成器，可以只写一个 yield 就实现上下文管理器：yield 之前的代码相当于 enter，之后的代码相当于 exit。如果 with 块内抛了异常，异常会被抛进 yield 处，因此必须在 yield 外层包 try/finally，否则清理逻辑会被跳过。
